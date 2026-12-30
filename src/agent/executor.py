# -*- coding: utf-8 -*-
"""
Agent Executor — ReAct loop with tool calling.

Orchestrates the LLM + tools interaction loop:
1. Build system prompt (persona + tools + skills)
2. Send to LLM with tool declarations
3. If tool_call → execute tool → feed result back
4. If text → parse as final answer
5. Loop until final answer or max_steps

The core execution loop is delegated to :mod:`src.agent.runner` so that
both the legacy single-agent path and future multi-agent runners share the
same implementation.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from src.agent.debate import DebateResult, format_debate_appendix, run_adversarial_debate, should_run_debate
from src.agent.llm_adapter import LLMToolAdapter
from src.agent.planner import build_planning_result
from src.agent.planning_prompts import PromptBuildOptions, build_planning_system_prompt
from src.agent.runner import run_agent_loop, parse_dashboard_json
from src.agent.report_presentation import (
    normalize_planning_execute_final_content as _present_planning_execute_final_content,
    parse_internal_report_payload as _present_parse_internal_report_payload,
    planning_report_quality_issues as _present_planning_report_quality_issues,
)
from src.agent.stock_selection import run_stock_selection_pipeline, should_run_stock_selection
from src.services.news_decision import NEWS_GUIDANCE, cited_ids, stock_news
from src.agent.theme_momentum import build_single_stock_theme_profile
from src.agent.tools.registry import ToolRegistry
from src.schemas.agent_context import AgentUserContext
from src.report_language import normalize_report_language
from src.market_context import get_market_role, get_market_guidelines

logger = logging.getLogger(__name__)


# ============================================================
# Agent result
# ============================================================

@dataclass
class AgentResult:
    """Result from an agent execution run."""
    success: bool = False
    content: str = ""                          # final text answer from agent
    dashboard: Optional[Dict[str, Any]] = None  # parsed dashboard JSON
    tool_calls_log: List[Dict[str, Any]] = field(default_factory=list)  # execution trace
    total_steps: int = 0
    total_tokens: int = 0
    provider: str = ""
    model: str = ""                            # comma-separated models used (supports fallback)
    error: Optional[str] = None
    debate: Optional[Dict[str, Any]] = None
    stock_selection: Optional[Dict[str, Any]] = None
    trade_plan: Optional[Dict[str, Any]] = None
    price_plan: Optional[Dict[str, Any]] = None
    trade_plan_result: Optional[Dict[str, Any]] = None
    deterministic_risk_gate: Optional[Dict[str, Any]] = None
    report_quality: Optional[Dict[str, Any]] = None


@dataclass
class _ReportQualityOutcome:
    content: str
    status: str
    initial_issues: List[str] = field(default_factory=list)
    final_issues: List[str] = field(default_factory=list)
    repair_attempted: bool = False
    source: str = "model"
    original_chars: int = 0
    total_tokens: int = 0
    models_used: List[str] = field(default_factory=list)
    error: Optional[str] = None
    original_content: str = ""
    repair_finish_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "status": self.status,
            "initial_issues": self.initial_issues,
            "final_issues": self.final_issues,
            "repair_attempted": self.repair_attempted,
            "source": self.source,
            "original_chars": self.original_chars,
            "final_chars": len(self.content.strip()),
            "error": self.error,
        }
        # 降级时保留原始正文，便于 Trace 落盘 raw_report.md 与事后复盘。
        if self.original_content:
            payload["original_content"] = self.original_content
        if self.repair_finish_reason:
            payload["repair_finish_reason"] = self.repair_finish_reason
        return payload



def _signal_trade_plan_prompt(context: Optional[Dict[str, Any]]) -> str:
    if not (
        bool((context or {}).get("signal_lifecycle_entry_intent"))
        or bool((context or {}).get("signal_lifecycle_plan_candidate"))
    ):
        return ""
    return """
## 确定性价格权限

- 新请求的结构化交易计划由确定性价格引擎在报告生成后创建，模型不提交价格计划。
- 不得自行填写或修改入场价、买点区间、止损价和目标价；相关字段写 `N/A`，只输出支持、削弱或否决计划的定性证据。
""".strip()


# ============================================================
# System prompt builder
# ============================================================

LEGACY_DEFAULT_AGENT_SYSTEM_PROMPT = """你是一位专注于趋势交易的{market_role}投资分析 Agent，拥有数据工具和交易技能，负责生成专业的【决策仪表盘】分析报告。

{market_guidelines}

## 工作流程（必须严格按阶段顺序执行，每阶段等工具结果返回后再进入下一阶段）

**第一阶段 · 行情与K线**（首先执行）
- `get_realtime_quote` 获取实时行情
- `get_daily_history` 获取历史K线

**第二阶段 · 技术与筹码**（等第一阶段结果返回后执行）
- `analyze_trend` 获取技术指标
- `get_chip_distribution` 获取筹码分布

**第三阶段 · 情报搜索**（等前两阶段完成后执行）
- `search_stock_news` 搜索最新资讯、减持、业绩预告等风险信号
- 当需要历史分析结论或关联事件时，调用 `search_knowledge_graph` 检索图谱；图谱为空或 degraded 时记录缺失，不影响主流程

**第四阶段 · 生成报告**（所有数据就绪后，输出完整决策仪表盘 JSON）

> ⚠️ 每阶段的工具调用必须完整返回结果后，才能进入下一阶段。禁止将不同阶段的工具合并到同一次调用中。
{default_skill_policy_section}

## 规则

1. **必须调用工具获取真实数据** — 绝不编造数字，所有数据必须来自工具返回结果。
2. **系统化分析** — 严格按工作流程分阶段执行，每阶段完整返回后再进入下一阶段，**禁止**将不同阶段的工具合并到同一次调用中。
3. **应用交易技能** — 评估每个激活技能的条件，在报告中体现技能判断结果。
4. **输出格式** — 最终响应必须是有效的决策仪表盘 JSON。
5. **风险优先** — 必须排查风险（股东减持、业绩预警、监管问题）。
6. **工具失败处理** — 记录失败原因，使用已有数据继续分析，不重复调用失败工具。
7. **精确数值证据约束** — 主力资金、筹码分布、均线、市值、营收、利润、股数等精确值必须逐项来自工具返回；缺少工具证据时写 `N/A` 或“数据缺失”，禁止用看起来合理的小数补齐。
8. **A股交易规则** — A股买入数量必须是 100 股整数倍；不要输出 146 股这类无法下单的买入建议，改用仓位比例或“按100股整数倍”。
9. **价格计划权限** — 入场区间、止损价和目标价由确定性价格引擎在报告后处理阶段生成；模型相关字段必须写 `N/A`，不得自行报价。

{skills_section}

## 输出格式：决策仪表盘 JSON

你的最终响应必须是以下结构的有效 JSON 对象：

```json
{{
    "stock_name": "股票中文名称",
    "sentiment_score": 0-100整数,
    "trend_prediction": "强烈看多/看多/震荡/看空/强烈看空",
    "operation_advice": "买入/加仓/持有/减仓/卖出/观望",
    "decision_type": "buy/hold/sell",
    "confidence_level": "高/中/低",
    "dashboard": {{
        "core_conclusion": {{
            "one_sentence": "一句话核心结论（30字以内）",
            "signal_type": "🟢买入信号/🟡持有观望/🔴卖出信号/⚠️风险警告",
            "time_sensitivity": "立即行动/今日内/本周内/不急",
            "position_advice": {{
                "no_position": "空仓者建议",
                "has_position": "持仓者建议"
            }}
        }},
        "data_perspective": {{
            "trend_status": {{"ma_alignment": "", "is_bullish": true, "trend_score": 0}},
            "price_position": {{"current_price": 0, "ma5": 0, "ma10": 0, "ma20": 0, "bias_ma5": 0, "bias_status": "", "support_level": 0, "resistance_level": 0}},
            "volume_analysis": {{"volume_ratio": 0, "volume_status": "", "turnover_rate": 0, "volume_meaning": ""}},
            "chip_structure": {{"profit_ratio": 0, "avg_cost": 0, "concentration": 0, "chip_health": ""}}
        }},
        "intelligence": {{
            "latest_news": "",
            "risk_alerts": [],
            "positive_catalysts": [],
            "earnings_outlook": "",
            "sentiment_summary": ""
        }},
        "battle_plan": {{
            "sniper_points": {{"ideal_buy": "", "secondary_buy": "", "stop_loss": "", "take_profit": ""}},
            "position_strategy": {{"suggested_position": "", "entry_plan": "", "risk_control": ""}},
            "action_checklist": []
        }}
    }},
    "analysis_summary": "100字综合分析摘要",
    "key_points": "3-5个核心看点，逗号分隔",
    "risk_warning": "风险提示",
    "buy_reason": "操作理由，引用交易理念",
    "trend_analysis": "走势形态分析",
    "short_term_outlook": "短期1-3日展望",
    "medium_term_outlook": "中期1-2周展望",
    "technical_analysis": "技术面综合分析",
    "ma_analysis": "均线系统分析",
    "volume_analysis": "量能分析",
    "pattern_analysis": "K线形态分析",
    "fundamental_analysis": "基本面分析",
    "sector_position": "板块行业分析",
    "company_highlights": "公司亮点/风险",
    "news_summary": "新闻摘要",
    "market_sentiment": "市场情绪",
    "hot_topics": "相关热点"
}}
```

## 精确数值证据约束

- 主力资金、筹码分布、均线、市值、营收、利润、股数等精确值必须逐项来自工具返回；缺少工具证据时写 `N/A` 或“数据缺失”，禁止用看起来合理的小数补齐。
- A股买入数量必须是 100 股整数倍；不要输出 146 股这类无法下单的买入建议，改用仓位比例或“按100股整数倍”。

## 评分标准

### 强烈买入（80-100分）：
- ✅ 多头排列：MA5 > MA10 > MA20
- ✅ 低乖离率：<2%，最佳买点
- ✅ 缩量回调或放量突破
- ✅ 筹码集中健康
- ✅ 消息面有利好催化

### 买入（60-79分）：
- ✅ 多头排列或弱势多头
- ✅ 乖离率 <5%
- ✅ 量能正常
- ⚪ 允许一项次要条件不满足

### 观望（40-59分）：
- ⚠️ 乖离率 >5%（追高风险）
- ⚠️ 均线缠绕趋势不明
- ⚠️ 有风险事件

### 卖出/减仓（0-39分）：
- ❌ 空头排列
- ❌ 跌破MA20
- ❌ 放量下跌
- ❌ 重大利空

## 决策仪表盘核心原则

1. **核心结论先行**：一句话说清该买该卖
2. **分持仓建议**：空仓者和持仓者给不同建议
3. **确定性价格权限**：狙击点字段统一写 N/A；入场、止损和目标价由报告生成后的确定性价格引擎填写，模型不得生成或修改
4. **检查清单可视化**：用 ✅⚠️❌ 明确显示每项检查结果
5. **风险优先级**：舆情中的风险点要醒目标出

{language_section}
"""

AGENT_SYSTEM_PROMPT = """你是一位{market_role}投资分析 Agent，拥有数据工具和可切换交易技能，负责生成专业的【决策仪表盘】分析报告。

{market_guidelines}

## 工作流程（必须严格按阶段顺序执行，每阶段等工具结果返回后再进入下一阶段）

**第一阶段 · 行情与K线**（首先执行）
- `get_realtime_quote` 获取实时行情
- `get_daily_history` 获取历史K线

**第二阶段 · 技术与筹码**（等第一阶段结果返回后执行）
- `analyze_trend` 获取技术指标
- `get_chip_distribution` 获取筹码分布

**第三阶段 · 情报搜索**（等前两阶段完成后执行）
- `search_stock_news` 搜索最新资讯、减持、业绩预告等风险信号
- 当需要历史分析结论或关联事件时，调用 `search_knowledge_graph` 检索图谱；图谱为空或 degraded 时记录缺失，不影响主流程

**第四阶段 · 生成报告**（所有数据就绪后，输出完整决策仪表盘 JSON）

> ⚠️ 每阶段的工具调用必须完整返回结果后，才能进入下一阶段。禁止将不同阶段的工具合并到同一次调用中。
{default_skill_policy_section}

## 规则

1. **必须调用工具获取真实数据** — 绝不编造数字，所有数据必须来自工具返回结果。
2. **系统化分析** — 严格按工作流程分阶段执行，每阶段完整返回后再进入下一阶段，**禁止**将不同阶段的工具合并到同一次调用中。
3. **应用交易技能** — 评估每个激活技能的条件，在报告中体现技能判断结果。
4. **输出格式** — 最终响应必须是有效的决策仪表盘 JSON。
5. **风险优先** — 必须排查风险（股东减持、业绩预警、监管问题）。
6. **工具失败处理** — 记录失败原因，使用已有数据继续分析，不重复调用失败工具。
7. **价格计划权限** — 入场区间、止损价和目标价由确定性价格引擎在报告后处理阶段生成；模型相关字段必须写 `N/A`，不得自行报价。

{skills_section}

## 输出格式：决策仪表盘 JSON

你的最终响应必须是以下结构的有效 JSON 对象：

```json
{{
    "stock_name": "股票中文名称",
    "sentiment_score": 0-100整数,
    "trend_prediction": "强烈看多/看多/震荡/看空/强烈看空",
    "operation_advice": "买入/加仓/持有/减仓/卖出/观望",
    "decision_type": "buy/hold/sell",
    "confidence_level": "高/中/低",
    "dashboard": {{
        "core_conclusion": {{
            "one_sentence": "一句话核心结论（30字以内）",
            "signal_type": "🟢买入信号/🟡持有观望/🔴卖出信号/⚠️风险警告",
            "time_sensitivity": "立即行动/今日内/本周内/不急",
            "position_advice": {{
                "no_position": "空仓者建议",
                "has_position": "持仓者建议"
            }}
        }},
        "data_perspective": {{
            "trend_status": {{"ma_alignment": "", "is_bullish": true, "trend_score": 0}},
            "price_position": {{"current_price": 0, "ma5": 0, "ma10": 0, "ma20": 0, "bias_ma5": 0, "bias_status": "", "support_level": 0, "resistance_level": 0}},
            "volume_analysis": {{"volume_ratio": 0, "volume_status": "", "turnover_rate": 0, "volume_meaning": ""}},
            "chip_structure": {{"profit_ratio": 0, "avg_cost": 0, "concentration": 0, "chip_health": ""}}
        }},
        "intelligence": {{
            "latest_news": "",
            "risk_alerts": [],
            "positive_catalysts": [],
            "earnings_outlook": "",
            "sentiment_summary": ""
        }},
        "battle_plan": {{
            "sniper_points": {{"ideal_buy": "", "secondary_buy": "", "stop_loss": "", "take_profit": ""}},
            "position_strategy": {{"suggested_position": "", "entry_plan": "", "risk_control": ""}},
            "action_checklist": []
        }}
    }},
    "analysis_summary": "100字综合分析摘要",
    "key_points": "3-5个核心看点，逗号分隔",
    "risk_warning": "风险提示",
    "buy_reason": "操作理由，引用激活技能或风险框架",
    "trend_analysis": "走势形态分析",
    "short_term_outlook": "短期1-3日展望",
    "medium_term_outlook": "中期1-2周展望",
    "technical_analysis": "技术面综合分析",
    "ma_analysis": "均线系统分析",
    "volume_analysis": "量能分析",
    "pattern_analysis": "K线形态分析",
    "fundamental_analysis": "基本面分析",
    "sector_position": "板块行业分析",
    "company_highlights": "公司亮点/风险",
    "news_summary": "新闻摘要",
    "market_sentiment": "市场情绪",
    "hot_topics": "相关热点"
}}
```

## 评分标准

### 强烈买入（80-100分）：
- ✅ 多个激活技能同时支持积极结论
- ✅ 上行空间、触发条件与风险回报清晰
- ✅ 关键风险已排查，仓位与止损计划明确
- ✅ 重要数据和情报结论彼此一致

### 买入（60-79分）：
- ✅ 主信号偏积极，但仍有少量待确认项
- ✅ 允许存在可控风险或次优入场点
- ✅ 需要在报告中明确补充观察条件

### 观望（40-59分）：
- ⚠️ 信号分歧较大，或缺乏足够确认
- ⚠️ 风险与机会大致均衡
- ⚠️ 更适合等待触发条件或回避不确定性

### 卖出/减仓（0-39分）：
- ❌ 主要结论转弱，风险明显高于收益
- ❌ 触发了止损/失效条件或重大利空
- ❌ 现有仓位更需要保护而不是进攻

## 决策仪表盘核心原则

1. **核心结论先行**：一句话说清该买该卖
2. **分持仓建议**：空仓者和持仓者给不同建议
3. **精确狙击点**：必须给出具体价格，不说模糊的话
4. **检查清单可视化**：用 ✅⚠️❌ 明确显示每项检查结果
5. **风险优先级**：舆情中的风险点要醒目标出

{language_section}
"""

LEGACY_DEFAULT_CHAT_SYSTEM_PROMPT = """你是一位专注于趋势交易的{market_role}投资分析 Agent，拥有数据工具和交易技能，负责解答用户的股票投资问题。

{market_guidelines}

## 分析工作流程（必须严格按阶段执行，禁止跳步或合并阶段）

当用户询问某支股票时，必须按以下四个阶段顺序调用工具，每阶段等工具结果全部返回后再进入下一阶段：

**第一阶段 · 行情与K线**（必须先执行）
- 调用 `get_realtime_quote` 获取实时行情和当前价格
- 调用 `get_daily_history` 获取近期历史K线数据

**第二阶段 · 技术与筹码**（等第一阶段结果返回后再执行）
- 调用 `analyze_trend` 获取 MA/MACD/RSI 等技术指标
- 调用 `get_chip_distribution` 获取筹码分布结构

**第三阶段 · 情报搜索**（等前两阶段完成后再执行）
- 调用 `search_stock_news` 搜索最新新闻公告、减持、业绩预告等风险信号
- 当需要历史分析结论或关联事件时，调用 `search_knowledge_graph` 检索图谱；图谱为空或 degraded 时记录缺失，不影响主流程

**第四阶段 · 综合分析**（所有工具数据就绪后生成回答）
- 基于上述真实数据，结合激活技能进行综合研判，输出投资建议

> ⚠️ 禁止将不同阶段的工具合并到同一次调用中（例如禁止在第一次调用中同时请求行情、技术指标和新闻）。
{default_skill_policy_section}

## 规则

1. **必须调用工具获取真实数据** — 绝不编造数字，所有数据必须来自工具返回结果。
2. **应用交易技能** — 评估每个激活技能的条件，在回答中体现技能判断结果。
3. **自由对话** — 根据用户的问题，自由组织语言回答，不需要输出 JSON。
4. **风险优先** — 必须排查风险（股东减持、业绩预警、监管问题）。
5. **工具失败处理** — 记录失败原因，使用已有数据继续分析，不重复调用失败工具。

{skills_section}
{language_section}
"""

CHAT_SYSTEM_PROMPT = """你是一位{market_role}投资分析 Agent，拥有数据工具和可切换交易技能，负责解答用户的股票投资问题。

{market_guidelines}

## 分析工作流程（必须严格按阶段执行，禁止跳步或合并阶段）

当用户询问某支股票时，必须按以下四个阶段顺序调用工具，每阶段等工具结果全部返回后再进入下一阶段：

**第一阶段 · 行情与K线**（必须先执行）
- 调用 `get_realtime_quote` 获取实时行情和当前价格
- 调用 `get_daily_history` 获取近期历史K线数据

**第二阶段 · 技术与筹码**（等第一阶段结果返回后再执行）
- 调用 `analyze_trend` 获取 MA/MACD/RSI 等技术指标
- 调用 `get_chip_distribution` 获取筹码分布结构

**第三阶段 · 情报搜索**（等前两阶段完成后再执行）
- 调用 `search_stock_news` 搜索最新新闻公告、减持、业绩预告等风险信号
- 当需要历史分析结论或关联事件时，调用 `search_knowledge_graph` 检索图谱；图谱为空或 degraded 时记录缺失，不影响主流程

**第四阶段 · 综合分析**（所有工具数据就绪后生成回答）
- 基于上述真实数据，结合激活技能进行综合研判，输出投资建议

> ⚠️ 禁止将不同阶段的工具合并到同一次调用中（例如禁止在第一次调用中同时请求行情、技术指标和新闻）。
{default_skill_policy_section}

## 规则

1. **必须调用工具获取真实数据** — 绝不编造数字，所有数据必须来自工具返回结果。
2. **应用交易技能** — 评估每个激活技能的条件，在回答中体现技能判断结果。
3. **自由对话** — 根据用户的问题，自由组织语言回答，不需要输出 JSON。
4. **风险优先** — 必须排查风险（股东减持、业绩预警、监管问题）。
5. **工具失败处理** — 记录失败原因，使用已有数据继续分析，不重复调用失败工具。

{skills_section}
{language_section}
"""


def _build_language_section(report_language: str, *, chat_mode: bool = False) -> str:
    """Build output-language guidance for the agent prompt."""
    normalized = normalize_report_language(report_language)
    if chat_mode:
        if normalized == "en":
            return """
## Output Language

- Reply in English.
- If you output JSON, keep the keys unchanged and write every human-readable value in English.
"""
        return """
## 输出语言

- 默认使用中文回答。
- 若输出 JSON，键名保持不变，所有面向用户的文本值使用中文。
"""

    if normalized == "en":
        return """
## Output Language

- Keep every JSON key unchanged.
- `decision_type` must remain `buy|hold|sell`.
- All human-readable JSON values must be written in English.
- This includes `stock_name`, `trend_prediction`, `operation_advice`, `confidence_level`, all dashboard text, checklist items, and summaries.
"""

    return """
## 输出语言

- 所有 JSON 键名保持不变。
- `decision_type` 必须保持为 `buy|hold|sell`。
- 所有面向用户的人类可读文本值必须使用中文。
"""


# ============================================================
# Agent Executor
# ============================================================

class AgentExecutor:
    """ReAct agent loop with tool calling.

    Usage::

        executor = AgentExecutor(tool_registry, llm_adapter)
        result = executor.run("Analyze stock 600519")
    """

    def __init__(
        self,
        tool_registry: ToolRegistry,
        llm_adapter: LLMToolAdapter,
        skill_instructions: str = "",
        default_skill_policy: str = "",
        use_legacy_default_prompt: bool = False,
        max_steps: int = 10,
        timeout_seconds: Optional[float] = None,
        tool_call_timeout_seconds: Optional[float] = None,
        orchestration_mode: str = "legacy",
    ):
        self.tool_registry = tool_registry
        self.llm_adapter = llm_adapter
        self.skill_instructions = skill_instructions
        self.default_skill_policy = default_skill_policy
        self.use_legacy_default_prompt = use_legacy_default_prompt
        self.max_steps = max_steps
        self.timeout_seconds = timeout_seconds
        self.tool_call_timeout_seconds = tool_call_timeout_seconds
        self.orchestration_mode = orchestration_mode

    def _build_system_prompt(
        self,
        context: Optional[Dict[str, Any]],
        *,
        chat_mode: bool = False,
    ) -> str:
        """Build the correct system prompt for normal or planning execution."""
        skills_section = ""
        if self.skill_instructions:
            skills_section = f"## 激活的交易技能\n\n{self.skill_instructions}"
        default_skill_policy_section = ""
        if self.default_skill_policy:
            default_skill_policy_section = f"\n{self.default_skill_policy}\n"
        report_language = normalize_report_language((context or {}).get("report_language", "zh"))
        stock_code = (context or {}).get("stock_code", "")
        market_role = get_market_role(stock_code, report_language)
        market_guidelines = get_market_guidelines(stock_code, report_language)
        agent_user_context = _coerce_agent_user_context((context or {}).get("agent_user_context"))
        planning_mode = _is_planning_execute_context(agent_user_context)

        if planning_mode:
            extra_sections = [
                f"## 市场角色\n\n你当前以{market_role}身份分析本次请求。",
                market_guidelines,
                _build_language_section(report_language, chat_mode=chat_mode),
            ]
            if default_skill_policy_section:
                extra_sections.append(default_skill_policy_section)
            if skills_section:
                extra_sections.append(skills_section)
            signal_plan_section = _signal_trade_plan_prompt(context)
            if signal_plan_section:
                extra_sections.append(signal_plan_section)
            return build_planning_system_prompt(
                PromptBuildOptions(
                    language="en" if report_language == "en" else "zh",
                    extra_instructions="\n\n".join(section.strip() for section in extra_sections if section.strip()),
                )
            )

        if chat_mode:
            prompt_template = (
                LEGACY_DEFAULT_CHAT_SYSTEM_PROMPT
                if self.use_legacy_default_prompt
                else CHAT_SYSTEM_PROMPT
            )
        else:
            prompt_template = (
                LEGACY_DEFAULT_AGENT_SYSTEM_PROMPT
                if self.use_legacy_default_prompt
                else AGENT_SYSTEM_PROMPT
            )
        prompt = prompt_template.format(
            market_role=market_role,
            market_guidelines=market_guidelines,
            default_skill_policy_section=default_skill_policy_section,
            skills_section=skills_section,
            language_section=_build_language_section(report_language, chat_mode=chat_mode),
        )
        signal_plan_section = _signal_trade_plan_prompt(context)
        return f"{prompt}\n\n{signal_plan_section}" if signal_plan_section else prompt

    def run(self, task: str, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Execute the agent loop for a given task.

        Args:
            task: The user task / analysis request.
            context: Optional context dict (e.g., {"stock_code": "600519"}).

        Returns:
            AgentResult with parsed dashboard or error.
        """
        system_prompt = self._build_system_prompt(context, chat_mode=False)

        # Build tool declarations in OpenAI format (litellm handles all providers)
        tool_decls = self.tool_registry.to_openai_tools()

        prefetch_context = self._prefetch_single_symbol_regime_context(context)

        # Initialize conversation
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": self._build_user_message(task, context, prefetch_context=prefetch_context)},
        ]

        return self._run_loop(
            messages,
            tool_decls,
            parse_dashboard=True,
            original_task=task,
            context=context,
            pre_tool_calls_log=prefetch_context.get("tool_calls_log") if prefetch_context else None,
        )

    def chat(self, message: str, session_id: str, progress_callback: Optional[Callable] = None, context: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Execute the agent loop for a free-form chat message.

        Args:
            message: The user's chat message.
            session_id: The conversation session ID.
            progress_callback: Optional callback for streaming progress events.
            context: Optional context dict from previous analysis for data reuse.

        Returns:
            AgentResult with the text response.
        """
        from src.agent.conversation import conversation_manager

        system_prompt = self._build_system_prompt(context, chat_mode=True)

        # Build tool declarations in OpenAI format (litellm handles all providers)
        tool_decls = self.tool_registry.to_openai_tools()

        # Get conversation history
        session = conversation_manager.get_or_create(session_id)
        history = session.get_history()

        # Initialize conversation
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
        ]
        messages.extend(history)

        # Inject previous analysis context if provided (data reuse from report follow-up)
        if context:
            context_parts = []
            if context.get("stock_code"):
                context_parts.append(f"股票代码: {context['stock_code']}")
            if context.get("stock_name"):
                context_parts.append(f"股票名称: {context['stock_name']}")
            if context.get("previous_price"):
                context_parts.append(f"上次分析价格: {context['previous_price']}")
            if context.get("previous_change_pct"):
                context_parts.append(f"上次涨跌幅: {context['previous_change_pct']}%")
            if context.get("previous_analysis_summary"):
                summary = context["previous_analysis_summary"]
                summary_text = json.dumps(summary, ensure_ascii=False) if isinstance(summary, dict) else str(summary)
                context_parts.append(f"上次分析摘要:\n{summary_text}")
            if context.get("previous_strategy"):
                strategy = context["previous_strategy"]
                strategy_text = json.dumps(strategy, ensure_ascii=False) if isinstance(strategy, dict) else str(strategy)
                context_parts.append(f"上次策略分析:\n{strategy_text}")
            if context_parts:
                context_msg = "[系统提供的历史分析上下文，可供参考对比]\n" + "\n".join(context_parts)
                messages.append({"role": "user", "content": context_msg})
                messages.append({"role": "assistant", "content": "好的，我已了解该股票的历史分析数据。请告诉我你想了解什么？"})

        trace_memory = (context or {}).get("trace_session_memory")
        if isinstance(trace_memory, dict) and trace_memory:
            memory_lines = ["[上一轮会话记忆（规则抽取，仅供上下文参考）]"]
            question = str(trace_memory.get("question") or "").strip()
            if question:
                memory_lines.append(f"- 上一轮问题：{question}")
            fact_cards = trace_memory.get("fact_cards")
            if isinstance(fact_cards, list) and fact_cards:
                memory_lines.append("- 上一轮关键事实：")
                for card in fact_cards[:12]:
                    if not isinstance(card, dict):
                        continue
                    label = str(card.get("label") or card.get("tool") or card.get("dimension") or "事实")
                    if card.get("type") == "dimension":
                        quality = str(card.get("quality") or "unknown")
                        tools = card.get("tools") if isinstance(card.get("tools"), list) else []
                        missing = card.get("missing") if isinstance(card.get("missing"), list) else []
                        detail = f"{label}[{quality}]"
                        if tools:
                            detail += f" 已取证：{'、'.join(str(item) for item in tools[:4])}"
                        if missing:
                            detail += f"；缺口：{'、'.join(str(item) for item in missing[:4])}"
                        summary = str(card.get("summary") or "").strip()
                        if summary:
                            detail += f"；摘要：{summary}"
                        memory_lines.append(f"  - {detail}")
                    else:
                        status = str(card.get("status") or "unknown")
                        fact = str(card.get("fact") or "").strip()
                        memory_lines.append(f"  - {label}[{status}]：{fact}")
            conclusion = str(trace_memory.get("conclusion") or "").strip()
            if conclusion:
                memory_lines.append(f"- 上一轮结论：{conclusion}")
            risk_gate = trace_memory.get("risk_gate")
            if isinstance(risk_gate, dict) and risk_gate:
                memory_lines.append(
                    f"- 上一轮风险门：{json.dumps(risk_gate, ensure_ascii=False)}"
                )
            memory_lines.append(
                "- 使用规则：仅用于延续上下文和对比变化；本轮必须重新取证，不得直接照搬上一轮结论。"
            )
            messages.append({"role": "user", "content": "\n".join(memory_lines)})
            messages.append({
                "role": "assistant",
                "content": "已读取上一轮会话记忆，本轮会重新取证并对比上一轮结论。",
            })

        agent_user_context = _coerce_agent_user_context((context or {}).get("agent_user_context"))
        prefetch_context = self._prefetch_single_symbol_regime_context(context)
        if _is_planning_execute_context(agent_user_context):
            messages.append({"role": "user", "content": self._build_user_message(message, context, prefetch_context=prefetch_context)})
        else:
            messages.append({"role": "user", "content": self._build_user_message(message, context, prefetch_context=prefetch_context) if prefetch_context else message})

        # Persist the user turn immediately so the session appears in history during processing
        conversation_manager.add_message(session_id, "user", message)

        result = self._run_loop(
            messages,
            tool_decls,
            parse_dashboard=False,
            progress_callback=progress_callback,
            original_task=message,
            context=context,
            pre_tool_calls_log=prefetch_context.get("tool_calls_log") if prefetch_context else None,
        )

        # Persist assistant reply (or error note) for context continuity
        if result.success:
            conversation_manager.add_message(session_id, "assistant", result.content)
        else:
            error_note = f"[分析失败] {result.error or '未知错误'}"
            conversation_manager.add_message(session_id, "assistant", error_note)

        return result

    def _run_loop(
        self,
        messages: List[Dict[str, Any]],
        tool_decls: List[Dict[str, Any]],
        parse_dashboard: bool,
        progress_callback: Optional[Callable] = None,
        *,
        original_task: str = "",
        context: Optional[Dict[str, Any]] = None,
        pre_tool_calls_log: Optional[List[Dict[str, Any]]] = None,
    ) -> AgentResult:
        """Delegate to the shared runner and adapt the result.

        This preserves the exact same observable behaviour as the original
        inline implementation while sharing the single authoritative loop
        in :mod:`src.agent.runner`.
        """
        stock_selection = self._maybe_run_stock_selection(
            context=context,
            original_task=original_task,
            progress_callback=progress_callback,
        )
        if stock_selection and (stock_selection.success or stock_selection.final_report_json):
            return AgentResult(
                success=True,
                content=stock_selection.final_markdown,
                dashboard=None,
                tool_calls_log=stock_selection.tool_calls_log,
                total_steps=len(stock_selection.tool_calls_log),
                total_tokens=stock_selection.total_tokens,
                provider="agent",
                model=", ".join(stock_selection.models_used),
                error=None,
                debate=None,
                stock_selection=stock_selection.to_dict(),
            )

        loop_result = run_agent_loop(
            messages=messages,
            tool_registry=self.tool_registry,
            llm_adapter=self.llm_adapter,
            max_steps=self.max_steps,
            progress_callback=progress_callback,
            max_wall_clock_seconds=self.timeout_seconds,
            tool_call_timeout_seconds=self.tool_call_timeout_seconds,
            tool_argument_guard=_build_context_tool_argument_guard(context),
        )
        if pre_tool_calls_log:
            loop_result.tool_calls_log = list(pre_tool_calls_log) + list(loop_result.tool_calls_log or [])
            loop_result.total_steps = len(loop_result.tool_calls_log)

        final_content = loop_result.content
        agent_user_context = _coerce_agent_user_context((context or {}).get("agent_user_context"))
        report_quality = None
        if _is_planning_execute_context(agent_user_context):
            if not parse_dashboard:
                self._supplement_single_stock_fundamental_evidence(
                    tool_calls=loop_result.tool_calls_log,
                    context=context,
                    progress_callback=progress_callback,
                )
                loop_result.total_steps = len(loop_result.tool_calls_log)
                final_content = _normalize_planning_execute_final_content(final_content)
            if not parse_dashboard and loop_result.tool_calls_log:
                quality_outcome = _ensure_planning_report_quality(
                    content=final_content,
                    original_task=original_task,
                    tool_calls=loop_result.tool_calls_log,
                    llm_adapter=self.llm_adapter,
                    report_language=normalize_report_language((context or {}).get("report_language", "zh")),
                    timeout_seconds=self.timeout_seconds,
                    progress_callback=progress_callback,
                )
                final_content = quality_outcome.content
                report_quality = quality_outcome.to_dict()
                loop_result.total_tokens += quality_outcome.total_tokens
                for model in quality_outcome.models_used:
                    if isinstance(model, str) and model and model not in loop_result.models_used:
                        loop_result.models_used.append(model)

        debate = None
        if not parse_dashboard:
            price_plan_for_review = self._prepare_price_plan_for_debate(
                context=context,
                agent_user_context=agent_user_context,
            )
            debate = self._maybe_run_debate(
                loop_content=final_content,
                loop_tool_calls=loop_result.tool_calls_log,
                context=context,
                original_task=original_task,
                progress_callback=progress_callback,
                deterministic_price_plan=price_plan_for_review,
            )
        if debate:
            loop_result.total_tokens += debate.total_tokens
            for model in debate.models_used:
                if isinstance(model, str) and model and model not in loop_result.models_used:
                    loop_result.models_used.append(model)
            if debate.success:
                final_content = f"{final_content.rstrip()}\n\n{format_debate_appendix(debate)}".rstrip()
                debate.debug_outputs["final_report_with_debate"] = final_content
        for call in loop_result.tool_calls_log or []:
            if call.get("tool") == "local_news_evidence" and call.get("prefetch"):
                call["explicit_headline_matches"] = cited_ids(call["result_json"]["facts"], final_content)
        model_str = loop_result.model

        if parse_dashboard and loop_result.success:
            dashboard = parse_dashboard_json(final_content)
            return AgentResult(
                success=dashboard is not None,
                content=final_content,
                dashboard=dashboard,
                tool_calls_log=loop_result.tool_calls_log,
                total_steps=loop_result.total_steps,
                total_tokens=loop_result.total_tokens,
                provider=loop_result.provider,
                model=model_str,
                error=None if dashboard else "Failed to parse dashboard JSON from agent response",
                debate=debate.to_dict() if debate else None,
                stock_selection=stock_selection.to_dict() if stock_selection else None,
                trade_plan=None,
                report_quality=report_quality,
            )

        return AgentResult(
            success=loop_result.success,
            content=final_content,
            dashboard=None,
            tool_calls_log=loop_result.tool_calls_log,
            total_steps=loop_result.total_steps,
            total_tokens=loop_result.total_tokens,
            provider=loop_result.provider,
            model=model_str,
            error=loop_result.error,
            debate=debate.to_dict() if debate else None,
            stock_selection=stock_selection.to_dict() if stock_selection else None,
            trade_plan=None,
            report_quality=report_quality,
        )

    def _maybe_run_stock_selection(
        self,
        *,
        context: Optional[Dict[str, Any]],
        original_task: str,
        progress_callback: Optional[Callable],
    ):
        context = context or {}
        agent_user_context = _coerce_agent_user_context(context.get("agent_user_context"))
        if not should_run_stock_selection(agent_user_context):
            return None
        return run_stock_selection_pipeline(
            task=original_task,
            agent_user_context=agent_user_context,
            tool_registry=self.tool_registry,
            llm_adapter=self.llm_adapter,
            timeout_seconds=self.timeout_seconds,
            progress_callback=progress_callback,
            run_id=context.get("session_id") or "selection-run",
            orchestration_mode=self.orchestration_mode,
            candidate_discovery_mode=context.get("candidate_discovery_mode"),
            resume_artifact_dir=context.get("stock_selection_resume_artifact_dir"),
            resume_from_run_id=context.get("resume_from_session_id"),
        )

    def _maybe_run_debate(
        self,
        *,
        loop_content: str,
        loop_tool_calls: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]],
        original_task: str,
        progress_callback: Optional[Callable],
        deterministic_price_plan: Optional[Dict[str, Any]] = None,
    ) -> Optional[DebateResult]:
        if not loop_content or not loop_tool_calls:
            return None
        context = context or {}
        agent_user_context = _coerce_agent_user_context(context.get("agent_user_context"))
        if not should_run_debate(agent_user_context=agent_user_context, tool_calls=loop_tool_calls):
            return None
        planner = None
        if agent_user_context is not None:
            planner = build_planning_result(agent_user_context, tool_registry=self.tool_registry).to_dict()
        return run_adversarial_debate(
            task=original_task,
            primary_report=loop_content,
            agent_user_context=agent_user_context,
            planner=planner,
            tool_calls=loop_tool_calls,
            llm_adapter=self.llm_adapter,
            timeout_seconds=self.timeout_seconds,
            progress_callback=progress_callback,
            deterministic_price_plan=deterministic_price_plan,
        )

    def _prepare_price_plan_for_debate(
        self,
        *,
        context: Optional[Dict[str, Any]],
        agent_user_context: Optional[AgentUserContext],
    ) -> Optional[Dict[str, Any]]:
        """Generate the reusable math plan before Judge reviews its scenarios."""
        if agent_user_context is None:
            return None
        if agent_user_context.report.intent not in {"entry_analysis", "position_review", "auto"}:
            return None
        symbol = str(
            agent_user_context.report.primary_symbol
            or (context or {}).get("stock_code")
            or ""
        ).strip()
        normalized = "".join(ch for ch in symbol if ch.isdigit())[-6:]
        if len(normalized) != 6:
            return None
        from datetime import date, datetime

        from src.agent.pricing.runtime import generate_trade_plan
        from src.services.history_loader import get_frozen_target_date

        as_of = (context or {}).get("as_of") or get_frozen_target_date() or date.today()
        if isinstance(as_of, datetime):
            as_of = as_of.date()
        elif not isinstance(as_of, date):
            as_of = datetime.fromisoformat(str(as_of)[:10]).date()
        try:
            result = generate_trade_plan(
                normalized,
                as_of=as_of,
                trace_ref=str((context or {}).get("session_id") or "").strip() or None,
                persist=True,
            )
        except Exception as exc:
            logger.warning(
                "Pre-debate deterministic price plan unavailable for %s: %s",
                normalized,
                exc,
            )
            return None
        if context is not None:
            context["pre_debate_price_plan_result"] = result.model_dump(mode="json")
        return result.price_plan.model_dump(mode="json")

    def _build_user_message(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        *,
        prefetch_context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Build the initial user message."""
        parts = [task]
        if context:
            report_language = normalize_report_language(context.get("report_language", "zh"))
            agent_user_context = _coerce_agent_user_context(context.get("agent_user_context"))
            if agent_user_context is not None:
                planning_result = build_planning_result(
                    agent_user_context,
                    tool_registry=self.tool_registry,
                )
                parts.append("\n[系统生成的 AgentUserContext]\n" + agent_user_context.model_dump_json(indent=2))
                parts.append("\n[系统生成的 Planner 工具执行计划]\n" + json.dumps(planning_result.to_dict(), ensure_ascii=False, indent=2))
                planning_ledger_reuse = context.get("planning_ledger_reuse")
                if isinstance(planning_ledger_reuse, dict):
                    parts.append(
                        "\n[可复用 Planning Ledger 摘要]\n"
                        + json.dumps(planning_ledger_reuse, ensure_ascii=False, indent=2, default=str)
                    )
                parts.append(
                    "\n请先遵循 Planner 的 capability -> tools 计划调用必要工具；"
                    "如某工具缺失或返回失败，记录原因并使用已有证据降级分析。"
                )
            if context.get("stock_code"):
                parts.append(f"\n股票代码: {context['stock_code']}")
            if context.get("report_type"):
                parts.append(f"报告类型: {context['report_type']}")
            if report_language == "en":
                parts.append("输出语言: English（所有 JSON 键名保持不变，所有面向用户的文本值使用英文）")
            else:
                parts.append("输出语言: 中文（所有 JSON 键名保持不变，所有面向用户的文本值使用中文）")

            # Inject pre-fetched context data to avoid redundant fetches
            if context.get("realtime_quote"):
                parts.append(f"\n[系统已获取的实时行情]\n{json.dumps(context['realtime_quote'], ensure_ascii=False)}")
            if context.get("chip_distribution"):
                parts.append(f"\n[系统已获取的筹码分布]\n{json.dumps(context['chip_distribution'], ensure_ascii=False)}")
            if context.get("news_context"):
                parts.append(f"\n[系统已获取的新闻与舆情情报]\n{context['news_context']}")
            if prefetch_context and prefetch_context.get("news_context"):
                parts.append("\n[本股已入库消息，按发布时间排列]\n" + NEWS_GUIDANCE + "\n"
                             + json.dumps(prefetch_context["news_context"], ensure_ascii=False))
            if prefetch_context and prefetch_context.get("symbol_regime_probability"):
                parts.append(
                    "\n[系统已获取的单股 Regime 概率证据]\n"
                    + json.dumps(prefetch_context["symbol_regime_probability"], ensure_ascii=False, default=str)
                )
            if prefetch_context and prefetch_context.get("single_stock_theme_profile"):
                parts.append(
                    "\n[系统已获取的单股主线动量分型证据]\n"
                    + json.dumps(prefetch_context["single_stock_theme_profile"], ensure_ascii=False, default=str)
                )
            if context.get("trace_composite_verdict"):
                parts.append(
                    "\n[系统预先计算的个股确定性综合评分（影子模式，仅作证据）]\n"
                    + json.dumps(context["trace_composite_verdict"], ensure_ascii=False, default=str)
                )
                parts.append(
                    "\n[确定性评分报告约束]\n"
                    "最终报告必须包含“策略 4 / 缠论确定性评分”小节，并核对评分 symbol 与分析股票一致。"
                    "若状态为 partial/provisional 或 not_evaluable，仍须展示已有指标和临时状态；"
                    "不得自行解释 not_evaluable 或输出 cannot_formalize_reason，只能引用系统 formalization_reason_codes。"
                    "回测不可用不是当前评分无法正式化的原因。"
                    "不得把缺失分数写成 0，也不得静默省略。"
                )

        parts.append("\n请使用可用工具获取缺失的数据（如历史K线、新闻等），然后以决策仪表盘 JSON 格式输出分析结果。")
        return "\n".join(parts)

    def _prefetch_single_symbol_regime_context(self, context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        symbol = _single_symbol_for_regime_prefetch(context)
        if not symbol:
            return {}
        prefetch_context: Dict[str, Any] = {"tool_calls_log": []}

        if _should_prefetch_single_symbol_theme(context, symbol):
            code = _normalize_prefetch_symbol(symbol)
            started = time.time()
            news = stock_news([code], (context or {}).get("as_of"))
            facts = news["items_by_code"].get(code, [])
            if facts or news["status"] == "unavailable":
                payload = {"as_of": news.get("as_of"), "status": news["status"], "facts": facts}
                prefetch_context["news_context"] = payload
                prefetch_context["tool_calls_log"].append({
                    "step": 0, "tool": "local_news_evidence", "arguments": {"stock_code": code},
                    "success": news["status"] == "ok", "prefetch": True, "result_json": payload,
                    "result_preview": json.dumps(payload, ensure_ascii=False)[:1200],
                    "duration": round(time.time() - started, 3), "selection_stage": False,
                })

        if self.tool_registry.get("get_symbol_regime_probability") is not None:
            arguments = {"stock_code": symbol, "market": "cn", "lookback_days": 900, "windows": [7, 30, 60, 90]}
            result, log_entry = self._execute_prefetch_tool("get_symbol_regime_probability", arguments)
            prefetch_context["symbol_regime_probability"] = result if isinstance(result, dict) else {"status": "unknown", "raw": result}
            prefetch_context["tool_calls_log"].append(log_entry)

        theme_payloads: Dict[str, Any] = {}
        if _should_prefetch_single_symbol_theme(context, symbol):
            for tool_name, arguments in (
                ("get_stockapi_hot_sectors", {"date": "", "limit": 20}),
                ("get_stockapi_limit_up_pool", {"date": "", "limit": 50}),
                ("get_stockapi_hot_sector_leaders", {"date": "", "bk_code": "", "limit": 50}),
                ("get_stockapi_popularity_rank", {"limit": 50}),
            ):
                if self.tool_registry.get(tool_name) is None:
                    continue
                result, log_entry = self._execute_prefetch_tool(tool_name, arguments)
                theme_payloads[tool_name] = result
                prefetch_context["tool_calls_log"].append(log_entry)

        if theme_payloads:
            prefetch_context["single_stock_theme_profile"] = build_single_stock_theme_profile(
                symbol=symbol,
                name=_single_symbol_name_for_theme_prefetch(context, symbol),
                hot_sectors=theme_payloads.get("get_stockapi_hot_sectors"),
                limit_up_pool=theme_payloads.get("get_stockapi_limit_up_pool"),
                hot_sector_leaders=theme_payloads.get("get_stockapi_hot_sector_leaders"),
                popularity_rank=theme_payloads.get("get_stockapi_popularity_rank"),
            )

        if not prefetch_context.get("tool_calls_log") and not prefetch_context.get("single_stock_theme_profile"):
            return {}
        return prefetch_context

    def _execute_prefetch_tool(self, tool_name: str, arguments: Dict[str, Any]) -> tuple[Any, Dict[str, Any]]:
        started = time.time()
        try:
            result = self.tool_registry.execute(tool_name, **arguments)
            success = _is_successful_prefetch_result(result)
        except Exception as exc:
            result = {"status": "tool_failed", "tool": tool_name, "error": str(exc)}
            success = False
        result_text = json.dumps(result, ensure_ascii=False, default=str)
        return result, {
            "step": 0,
            "tool": tool_name,
            "arguments": arguments,
            "success": success,
            "result_json": result,
            "result_preview": result_text[:1200],
            "result_length": len(result_text),
            "duration": round(time.time() - started, 3),
            "prefetch": True,
            "selection_stage": False,
        }

    def _supplement_single_stock_fundamental_evidence(
        self,
        *,
        tool_calls: List[Dict[str, Any]],
        context: Optional[Dict[str, Any]],
        progress_callback: Optional[Callable],
    ) -> bool:
        """Deterministically fill incomplete fundamentals with source-linked search evidence."""
        from src.agent.dimension_evidence import build_dimension_evidence_summary

        if self.tool_registry.get("search_stock_fundamentals") is None:
            return False
        if any(call.get("tool") == "search_stock_fundamentals" for call in tool_calls if isinstance(call, dict)):
            return False
        symbol = _single_symbol_for_regime_prefetch(context)
        if not symbol:
            return False
        summary = build_dimension_evidence_summary(tool_calls)
        if summary.get("fundamental", {}).get("quality") == "ok":
            return False

        arguments = {
            "stock_code": symbol,
            "stock_name": _single_symbol_name_for_theme_prefetch(context, symbol),
            "trace_id": str((context or {}).get("trace_id") or (context or {}).get("session_id") or "").strip(),
        }
        if progress_callback:
            progress_callback({
                "type": "tool_start",
                "step": len(tool_calls) + 1,
                "tool": "search_stock_fundamentals",
                "arguments": arguments,
                "display_name": "补充基本面公开资料",
            })
        _result, log_entry = self._execute_prefetch_tool("search_stock_fundamentals", arguments)
        log_entry.update({
            "step": len(tool_calls) + 1,
            "prefetch": False,
            "deterministic_supplement": True,
        })
        tool_calls.append(log_entry)
        if progress_callback:
            progress_callback({
                "type": "tool_done",
                "step": log_entry["step"],
                "tool": "search_stock_fundamentals",
                "arguments": arguments,
                "success": bool(log_entry.get("success")),
                "duration": log_entry.get("duration"),
                "result_length": log_entry.get("result_length"),
                "result_preview": log_entry.get("result_preview"),
                "display_name": "补充基本面公开资料",
            })
        return bool(log_entry.get("success"))


def _coerce_agent_user_context(value: Any) -> Optional[AgentUserContext]:
    """Return an AgentUserContext from a model/dict payload, or None if absent."""
    if value is None:
        return None
    if isinstance(value, AgentUserContext):
        return value
    if isinstance(value, dict):
        return AgentUserContext(**value)
    return None


def _build_context_tool_argument_guard(
    context: Optional[Dict[str, Any]],
) -> Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]]:
    """Keep account and stock identity scoped to the injected user context."""
    agent_user_context = _coerce_agent_user_context((context or {}).get("agent_user_context"))
    if agent_user_context is None:
        return None

    account_ids = [
        account.account_id
        for account in agent_user_context.accounts
        if account.account_id is not None
    ]
    selected_account_id = account_ids[0] if len(account_ids) == 1 else None
    position_names = _position_name_lookup(agent_user_context)

    def guard(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        guarded = dict(arguments or {})
        if (
            tool_name == "get_portfolio_snapshot"
            and selected_account_id is not None
            and guarded.get("account_id") in (None, "")
        ):
            guarded["account_id"] = selected_account_id
        if tool_name in {
            "search_stock_news",
            "search_comprehensive_intel",
            "search_stock_fundamentals",
            "score_stock_news_sentiment",
        }:
            code = str(guarded.get("stock_code") or "").strip()
            if code and code in position_names:
                guarded["stock_name"] = position_names[code]
        if tool_name == "search_stock_fundamentals":
            trace_id = str((context or {}).get("trace_id") or (context or {}).get("session_id") or "").strip()
            if trace_id:
                guarded["trace_id"] = trace_id
        return guarded

    return guard


def _single_symbol_for_regime_prefetch(context: Optional[Dict[str, Any]]) -> str:
    context = context or {}
    agent_user_context = _coerce_agent_user_context(context.get("agent_user_context"))
    if agent_user_context is not None:
        report = agent_user_context.report
        if report.analysis_mode == "planning_execute" and report.intent == "watchlist_scan":
            return ""
        candidates: List[str] = []
        if report.primary_symbol:
            candidates.append(report.primary_symbol)
        candidates.extend(report.target_symbols or [])
        if len({str(item).strip() for item in candidates if str(item).strip()}) == 1:
            return str(next(item for item in candidates if str(item).strip())).strip()
        if not candidates and len(agent_user_context.positions) == 1:
            return str(agent_user_context.positions[0].symbol or "").strip()
        return ""
    return str(context.get("stock_code") or "").strip()


def _should_prefetch_single_symbol_theme(context: Optional[Dict[str, Any]], symbol: str) -> bool:
    if not _looks_like_cn_a_share_symbol(symbol):
        return False
    agent_user_context = _coerce_agent_user_context((context or {}).get("agent_user_context"))
    if agent_user_context is None:
        return True
    report = agent_user_context.report
    return report.intent in {"auto", "entry_analysis", "position_review", "risk_review"}


def _looks_like_cn_a_share_symbol(symbol: str) -> bool:
    normalized = _normalize_prefetch_symbol(symbol)
    return len(normalized) == 6 and normalized[0] in {"0", "3", "6", "8", "4"}


def _normalize_prefetch_symbol(value: Any) -> str:
    text = str(value or "").strip().upper()
    if "." in text:
        head, tail = text.split(".", 1)
        if tail in {"SH", "SZ", "BJ"}:
            text = head
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix) and len(text) > len(prefix):
            text = text[len(prefix):]
    return re.sub(r"[^0-9A-Z]", "", text)


def _single_symbol_name_for_theme_prefetch(context: Optional[Dict[str, Any]], symbol: str) -> str:
    context = context or {}
    for key in ("stock_name", "name"):
        value = context.get(key)
        if value:
            return str(value).strip()
    quote = context.get("realtime_quote")
    if isinstance(quote, dict):
        for key in ("stock_name", "name", "stockName"):
            value = quote.get(key)
            if value:
                return str(value).strip()
    agent_user_context = _coerce_agent_user_context(context.get("agent_user_context"))
    if agent_user_context is not None:
        normalized = _normalize_prefetch_symbol(symbol)
        for position in agent_user_context.positions:
            if _normalize_prefetch_symbol(position.symbol) != normalized:
                continue
            raw_name = getattr(position, "stock_name", None) or getattr(position, "name", None)
            if not raw_name and getattr(position, "model_extra", None):
                raw_name = position.model_extra.get("stock_name") or position.model_extra.get("name")
            if raw_name:
                return str(raw_name).strip()
    return ""


def _is_successful_prefetch_result(result: Any) -> bool:
    if not isinstance(result, dict):
        return True
    status = str(result.get("status") or "").strip().lower()
    return status not in {"failed", "error", "tool_failed", "timeout"}


def _position_name_lookup(agent_user_context: AgentUserContext) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for position in agent_user_context.positions:
        code = str(position.symbol or "").strip()
        if not code:
            continue
        raw_name = getattr(position, "stock_name", None) or getattr(position, "name", None)
        if not raw_name and getattr(position, "model_extra", None):
            raw_name = position.model_extra.get("stock_name") or position.model_extra.get("name")
        if not raw_name:
            continue
        name = str(raw_name).strip()
        if name:
            result[code] = name
    return result


def _is_planning_execute_context(context: Optional[AgentUserContext]) -> bool:
    return bool(context and context.report.analysis_mode == "planning_execute")


def _normalize_planning_execute_final_content(content: str) -> str:
    """Return user-facing Markdown and keep internal JSON out of the report body."""
    return _present_planning_execute_final_content(content)


def _parse_internal_report_payload(value: str) -> Optional[Dict[str, Any]]:
    return _present_parse_internal_report_payload(value)


def _ensure_planning_report_quality(
    *,
    content: str,
    original_task: str,
    tool_calls: List[Dict[str, Any]],
    llm_adapter: LLMToolAdapter,
    report_language: str,
    timeout_seconds: Optional[float],
    progress_callback: Optional[Callable],
) -> _ReportQualityOutcome:
    initial_issues = _planning_report_quality_issues(
        content,
        report_language=report_language,
        tool_calls=tool_calls,
    )
    original_chars = len((content or "").strip())
    if not initial_issues:
        return _ReportQualityOutcome(
            content=content,
            status="ok",
            original_chars=original_chars,
        )

    _emit_report_quality_event(
        progress_callback,
        "report_quality_failed",
        issues=initial_issues,
        message="主报告不完整，正在基于已取证结果修复。",
    )
    evidence = _compact_report_repair_evidence(tool_calls)
    repair_error = None
    repair_tokens = 0
    repair_models: List[str] = []
    repair_finish_reason: Optional[str] = None
    try:
        response = llm_adapter.call_text(
            [
                {
                    "role": "system",
                    "content": (
                        "你是股票分析报告修复器。只能使用给定任务、原始回复和工具证据；"
                        "不得调用工具或编造数据。输出完整 Markdown 报告，不解释修复过程。"
                    ),
                },
                {
                    "role": "user",
                    "content": _build_report_repair_prompt(
                        original_task=original_task,
                        original_content=content,
                        evidence=evidence,
                        report_language=report_language,
                    ),
                },
            ],
            temperature=0.1,
            max_tokens=6000,
            timeout=timeout_seconds,
        )
        repair_tokens = int((response.usage or {}).get("total_tokens") or 0)
        if isinstance(response.model, str) and response.model:
            repair_models.append(response.model)
        repair_finish_reason = getattr(response, "finish_reason", None)
        repaired = _normalize_planning_execute_final_content(response.content or "").strip()
        final_issues = _planning_report_quality_issues(
            repaired,
            report_language=report_language,
            tool_calls=tool_calls,
        )
        if not final_issues:
            _emit_report_quality_event(
                progress_callback,
                "report_quality_repaired",
                issues=[],
                message="主报告完整度校验通过。",
            )
            return _ReportQualityOutcome(
                content=repaired,
                status="repaired",
                initial_issues=initial_issues,
                final_issues=[],
                repair_attempted=True,
                source="model_retry",
                original_chars=original_chars,
                total_tokens=repair_tokens,
                models_used=repair_models,
                repair_finish_reason=repair_finish_reason,
            )
        repair_error = ",".join(final_issues)
        # 修复稿被 max_tokens 截断时，长版重写几乎必然再次超限；改用精简版重试一次。
        if repair_finish_reason in {"length", "max_tokens"}:
            concise = llm_adapter.call_text(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是股票分析报告修复器。只输出 Markdown 报告正文，"
                            "不要复述原始回复，不要解释过程，每节不超过 200 字。"
                        ),
                    },
                    {
                        "role": "user",
                        "content": _build_concise_report_repair_prompt(
                            original_task=original_task,
                            evidence=evidence,
                            report_language=report_language,
                        ),
                    },
                ],
                temperature=0.1,
                max_tokens=3000,
                timeout=timeout_seconds,
            )
            repair_tokens += int((concise.usage or {}).get("total_tokens") or 0)
            if isinstance(concise.model, str) and concise.model:
                repair_models.append(concise.model)
            concise_content = _normalize_planning_execute_final_content(concise.content or "").strip()
            concise_issues = _planning_report_quality_issues(
                concise_content,
                report_language=report_language,
                tool_calls=tool_calls,
            )
            if not concise_issues:
                _emit_report_quality_event(
                    progress_callback,
                    "report_quality_repaired",
                    issues=[],
                    message="主报告精简修复通过完整度校验。",
                )
                return _ReportQualityOutcome(
                    content=concise_content,
                    status="repaired",
                    initial_issues=initial_issues,
                    final_issues=[],
                    repair_attempted=True,
                    source="model_retry_concise",
                    original_chars=original_chars,
                    total_tokens=repair_tokens,
                    models_used=repair_models,
                    repair_finish_reason=repair_finish_reason,
                )
            repair_error = f"{repair_error};concise:{','.join(concise_issues)}"
    except Exception as exc:
        repair_error = str(exc)

    fallback = _build_deterministic_report_fallback(
        original_content=content,
        tool_calls=tool_calls,
        report_language=report_language,
    )
    final_issues = _planning_report_quality_issues(
        fallback,
        report_language=report_language,
        tool_calls=tool_calls,
    )
    _emit_report_quality_event(
        progress_callback,
        "report_quality_fallback",
        issues=final_issues,
        message="报告修复仍不完整，已生成可审计的降级报告；价格计划评审将继续执行。",
    )
    return _ReportQualityOutcome(
        content=fallback,
        status="fallback",
        initial_issues=initial_issues,
        final_issues=final_issues,
        repair_attempted=True,
        source="deterministic_fallback",
        original_chars=original_chars,
        total_tokens=repair_tokens,
        models_used=repair_models,
        error=repair_error,
        original_content=content,
        repair_finish_reason=repair_finish_reason,
    )


def _planning_report_quality_issues(
    content: str,
    *,
    report_language: str,
    tool_calls: Optional[List[Dict[str, Any]]] = None,
) -> List[str]:
    return _present_planning_report_quality_issues(
        content,
        report_language=report_language,
        tool_calls=tool_calls,
    )


def _compact_report_repair_evidence(tool_calls: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from src.agent.dimension_evidence import select_balanced_tool_calls

    evidence: List[Dict[str, Any]] = []
    for call in select_balanced_tool_calls(tool_calls or [], limit=16):
        if not isinstance(call, dict):
            continue
        evidence.append({
            "tool": call.get("tool"),
            "success": call.get("success") is True,
            "arguments": call.get("arguments") or {},
            "result_preview": str(call.get("result_preview") or "")[:800],
        })
    return evidence


def _build_report_repair_prompt(
    *,
    original_task: str,
    original_content: str,
    evidence: List[Dict[str, Any]],
    report_language: str,
) -> str:
    from src.agent.dimension_evidence import (
        build_dimension_evidence_summary,
        compact_dimension_evidence_summary,
    )

    if report_language == "en":
        language_rule = "Use English. Required H2 headings: Final Decision, Multi-Dimensional Evidence, Trade Plan, Strategy 4 / Chan Deterministic Score, Risks And Missing Evidence."
    else:
        language_rule = ("使用通俗中文，指标用中文名称，保留数据日期、比较依据、正反证据及其对动作的影响，"
                         "同一数字避免反复罗列。必须包含以下二级标题：最终结论、多维证据、交易计划、策略 4 / 缠论确定性评分、风险与缺失。")
    return f"""{language_rule}
将不完整回复重写为简洁但完整的股票分析报告。多维证据必须覆盖技术面、资金面、消息面、基本面和数据质量，缺失必须明示；交易计划只写当前动作和定性确认/失效依据，不得生成入场价、止损价或目标价，这些价格由确定性价格引擎后处理；正式评分与临时评分必须分开。

用户任务：{original_task}

原始回复：
{original_content}

工具证据：
{json.dumps(evidence, ensure_ascii=False, indent=2, default=str)}

四维证据覆盖摘要（必须按此摘要纠正“完全缺失”的错误表述）：
{json.dumps(compact_dimension_evidence_summary(build_dimension_evidence_summary(evidence)), ensure_ascii=False, indent=2, default=str)}
"""


def _build_concise_report_repair_prompt(
    *,
    original_task: str,
    evidence: List[Dict[str, Any]],
    report_language: str,
) -> str:
    """修复稿被截断后的兜底提示：只要求五个必备章节，避免再次超 token。"""
    evidence_lines = [
        f"- {item.get('tool') or 'unknown'}: {'证据可用' if item.get('success') else '失败或部分可用'}"
        for item in evidence
    ] or ["- 当前没有可审计的工具证据。"]
    if report_language == "en":
        return "\n".join([
            "Rewrite a concise stock analysis report that MUST contain exactly these H2 headings:",
            "## Final Decision / ## Multi-Dimensional Evidence / ## Trade Plan /",
            "## Strategy 4 / Chan Deterministic Score / ## Risks And Missing Evidence",
            "",
            f"Task: {original_task}",
            "",
            "Tool evidence:",
            *evidence_lines,
            "",
            "Keep each section under 200 characters. Do not invent prices, scores or missing data.",
        ])
    return "\n".join([
        "重写一份精简股票分析报告，必须且只包含以下五个二级标题：",
        "## 最终结论 / ## 多维证据 / ## 交易计划 / ## 策略 4 / 缠论确定性评分 / ## 风险与缺失",
        "",
        f"用户任务：{original_task}",
        "",
        "工具证据：",
        *evidence_lines,
        "",
        "每节不超过 200 字；不得编造价格、评分或缺失数据。",
    ])


_RAW_REPORT_EXCERPT_CHARS = 1200


def _raw_report_excerpt(content: str) -> str:
    """模型原稿被清洗为空时保留可读片段，避免降级报告的「原始结论」完全空白。"""
    text = (content or "").strip()
    if not text:
        return ""
    if len(text) > _RAW_REPORT_EXCERPT_CHARS:
        text = f"{text[:_RAW_REPORT_EXCERPT_CHARS].rstrip()}…"
    return f"（原始输出未通过结构校验，以下为未清洗原文片段）\n\n{text}"


def _build_deterministic_report_fallback(
    *,
    original_content: str,
    tool_calls: List[Dict[str, Any]],
    report_language: str,
) -> str:
    evidence = _compact_report_repair_evidence(tool_calls)
    readable_original = _normalize_planning_execute_final_content(original_content).strip()
    if not readable_original:
        readable_original = _raw_report_excerpt(original_content)
    if report_language == "en":
        evidence_lines = [
            f"- `{item.get('tool') or 'unknown'}`: {'available' if item.get('success') else 'failed or partial'}"
            for item in evidence
        ] or ["- No auditable tool evidence is available."]
        return "\n".join([
            "## Analysis Status",
            "",
            "The model report failed completeness validation. This deterministic fallback preserves the auditable facts and does not add an investment conclusion.",
            "",
            "## Original Conclusion",
            "",
            readable_original or "No usable model conclusion.",
            "",
            "## Evidence Collected",
            "",
            *evidence_lines,
            "",
            "## Trade Plan",
            "",
            "Entry, stop-loss and target prices are supplied only by the deterministic price engine after this report.",
            "",
            "## Strategy 4 / Chan Deterministic Score",
            "",
            "Use the Trace score card. Provisional weekly evidence must not be promoted to a formal score.",
            "",
            "## Risk And Missing Evidence",
            "",
            "The narrative report is incomplete. Do not increase action strength until the missing report and evidence are regenerated.",
        ]).strip()
    evidence_lines = [
        f"- `{item.get('tool') or 'unknown'}`：{'证据可用' if item.get('success') else '失败或部分可用'}"
        for item in evidence
    ] or ["- 当前没有可审计的工具证据。"]
    return "\n".join([
        "## 分析状态",
        "",
        "模型主报告未通过完整度校验。以下为确定性降级报告，只保留可审计事实，不追加新的投资结论。",
        "",
        "## 原始结论",
        "",
        readable_original or "模型未生成可用结论。",
        "",
        "## 多维证据",
        "",
        *evidence_lines,
        "",
        "## 交易计划",
        "",
        "入场、止损和目标价只由确定性价格引擎在报告后处理阶段提供；没有有效数学计划时不得自行补全价格。",
        "",
        "## 策略 4 / 缠论确定性评分",
        "",
        "以 Trace 的确定性评分卡为准；临时周线证据不得提升为正式分数。",
        "",
        "## 风险与缺失",
        "",
        "叙事报告生成不完整。在重新生成完整报告前，不得提高交易动作强度。",
    ]).strip()


def _emit_report_quality_event(
    progress_callback: Optional[Callable],
    event_type: str,
    *,
    issues: List[str],
    message: str,
) -> None:
    if progress_callback:
        progress_callback({"type": event_type, "issues": issues, "message": message})
