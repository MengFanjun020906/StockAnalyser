# -*- coding: utf-8 -*-
"""
Shared runner — extracted LLM + tool execution loop.

Provides ``run_agent_loop``, the single authoritative implementation of the
ReAct execute-loop that was previously inlined inside ``AgentExecutor._run_loop``.
All current and future agents should delegate to this runner instead of
re-implementing the loop themselves.

Design goals:
- Keep the same observable behaviour as the original ``_run_loop``
- Accept pluggable callbacks for progress, message history, and result handling
- Remain stateless — all mutable state lives in the caller
"""

from __future__ import annotations

import json
import logging
import re
import time
import contextvars
import hashlib
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError, wait
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from src.agent.llm_adapter import LLMToolAdapter
from src.agent.metric_semantics import apply_metric_semantics
from src.agent.research_catalog import RECORD_TOOLS
from src.agent.tools.registry import ToolRegistry
from src.storage import persist_llm_usage as _persist_usage

logger = logging.getLogger(__name__)

# Tool name → friendly label for progress messages
_THINKING_TOOL_LABELS: Dict[str, str] = {
    "discover_watchlist_candidates": "候选股发现",
    "detect_market_regime": "市场状态识别",
    "get_realtime_quote": "行情获取",
    "get_daily_history": "K线数据获取",
    "analyze_trend": "技术指标分析",
    "analyze_price_structure": "价格结构分析",
    "get_chip_distribution": "筹码分布分析",
    "search_stock_news": "新闻搜索",
    "search_comprehensive_intel": "综合情报搜索",
    "get_market_indices": "市场概览获取",
    "get_sector_rankings": "行业板块分析",
    "get_analysis_context": "历史分析上下文",
    "get_stock_info": "旧版基本面聚合（已废弃）",
    "analyze_pattern": "K线形态识别",
    "get_volume_analysis": "量能分析",
    "calculate_ma": "均线计算",
    "get_skill_backtest_summary": "技能回测概览",
    "get_strategy_backtest_summary": "策略回测概览",
    "get_stock_backtest_summary": "个股回测数据",
}


_HEAVY_TOOL_TIMEOUT_FLOOR_SECONDS: Dict[str, float] = {
    # These tools already run multiple bounded inner components and return
    # structured diagnostics. A flat 30s runner shell can kill them before that
    # diagnostic payload is produced.
    "detect_market_regime": 60.0,
    "discover_watchlist_candidates": 90.0,
    "get_capital_flow": 45.0,
    "get_chip_distribution": 75.0,
    "get_market_indices": 45.0,
    "get_market_sentiment_snapshot": 45.0,
    "get_realtime_quote": 45.0,
    "get_tushare_financial_indicators": 45.0,
    "get_volume_analysis": 45.0,
}


# ============================================================
# RunLoopResult — the output of one run_agent_loop invocation
# ============================================================

@dataclass
class RunLoopResult:
    """Output produced by :func:`run_agent_loop`."""

    success: bool = False
    content: str = ""
    tool_calls_log: List[Dict[str, Any]] = field(default_factory=list)
    total_steps: int = 0
    total_tokens: int = 0
    provider: str = ""
    models_used: List[str] = field(default_factory=list)
    error: Optional[str] = None
    # Raw messages list at the end of the loop (callers may want to persist)
    messages: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def model(self) -> str:
        """Comma-separated de-duplicated model names used during the run."""
        return ", ".join(dict.fromkeys(m for m in self.models_used if m))


# ============================================================
# Helpers
# ============================================================

def serialize_tool_result(result: Any) -> str:
    """Serialize a tool result to a JSON string consumable by an LLM."""
    if result is None:
        return json.dumps({"result": None})
    if isinstance(result, str):
        return result
    if isinstance(result, (dict, list)):
        try:
            return json.dumps(result, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(result)
    if hasattr(result, "__dict__"):
        try:
            d = {k: v for k, v in result.__dict__.items() if not k.startswith("_")}
            return json.dumps(d, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(result)
    return str(result)


def _preview_tool_result(result_str: str, max_chars: int = 1200) -> str:
    """Return a bounded preview for developer traces without bloating payloads."""
    text = result_str if isinstance(result_str, str) else str(result_str)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"...[truncated {len(text) - max_chars} chars]"


def compact_tool_result_for_model(tool_name: str, result_str: str, *, research: bool = False) -> str:
    """Return a bounded, evidence-preserving tool payload for the next LLM turn.

    The trace keeps the raw result preview/length; the model only needs a compact
    fact card. This prevents long OHLC arrays, raw articles, and transport logs
    from diluting attention in single-stock ReAct runs.
    """
    text = result_str if isinstance(result_str, str) else str(result_str)
    digest = hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16]
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        compact_payload: Any = _truncate_text(text, 3000)
    else:
        compact_payload = apply_metric_semantics(tool_name, _compact_tool_payload(tool_name, payload, research=research))

    wrapper = {
        "tool": tool_name,
        "context_policy": "compact_tool_fact_card",
        "raw_result": {
            "sha256_16": digest,
            "length": len(text),
            "omitted_from_model": len(text) > 0,
        },
        "result": compact_payload,
    }
    return json.dumps(wrapper, ensure_ascii=False, default=str)


_RESEARCH_PAGED_TOOLS = {"research_theme_members", "research_disclosure", "research_company_reply", "research_segments"}


def _compact_tool_payload(tool_name: str, payload: Any, *, research: bool = False) -> Any:
    if not isinstance(payload, dict):
        return _compact_value_for_model(payload)

    if tool_name in _RESEARCH_PAGED_TOOLS:
        # The producer already bounds each page. Sampling it again skips members.
        return payload
    profile = resolve_tool_etl_profile(tool_name)
    if profile == "quote":
        return _compact_keep_fields(payload, _QUOTE_FIELDS)
    if profile == "history":
        return _compact_history_payload(payload)
    if profile == "technical":
        return _compact_keep_fields(payload, _TECHNICAL_FIELDS, include_errors=True)
    if profile == "price_structure":
        return _compact_price_structure_payload(payload)
    if profile == "chip":
        return _compact_chip_payload(payload)
    if profile == "stock_info":
        return _compact_stock_info_payload(payload)
    if profile == "business_context":
        return _compact_keep_fields(payload, _BUSINESS_CONTEXT_FIELDS, include_errors=True)
    if profile == "portfolio":
        return _compact_portfolio_payload(payload)
    if profile == "capital_flow":
        return _compact_capital_flow_payload(payload)
    if profile == "market_flow":
        return _compact_table_payload(
            payload,
            item_keys=(
                "items",
                "data",
                "top",
                "bottom",
                "top_sectors",
                "bottom_sectors",
                "top_inflow_sectors",
                "top_outflow_sectors",
            ),
        )
    if profile == "tushare_table":
        table = _compact_table_payload(payload)
        if research and tool_name == "get_tushare_financial_statements" and isinstance(payload.get("blocks"), dict):
            table["blocks"] = {name: _compact_table_payload(block) for name, block in payload["blocks"].items()
                               if name in {"income", "balancesheet", "cashflow"} and isinstance(block, dict)}
        return table
    if profile == "news":
        return _compact_news_payload(payload, item_keys=("results", "items", "materials", "news", "events", "announcements", "alerts", "sections"))
    if profile == "market_indices":
        return _compact_table_payload(payload, item_keys=("indices", "items", "data"))
    if profile == "market_regime":
        return _compact_market_regime_payload(payload)
    if profile == "candidate_discovery":
        return _compact_candidate_payload(payload)
    if profile == "backtest":
        return _compact_backtest_payload(payload)
    if profile == "knowledge_graph":
        return _compact_table_payload(payload, item_keys=("results", "items", "nodes", "episodes"))
    if profile == "trade_plan":
        return _compact_mapping_for_model(payload, depth=0)

    payload = dict(payload)
    payload["etl_warning"] = f"unprofiled tool: {tool_name}"
    return _compact_mapping_for_model(payload, depth=0)


_QUOTE_FIELDS = (
    "code", "name", "price", "change_pct", "change_amount", "volume", "amount",
    "volume_ratio", "turnover_rate", "amplitude", "open", "high", "low",
    "pre_close", "pe_ratio", "pb_ratio", "total_mv", "circ_mv", "change_60d",
    "market_state", "trade_date", "quote_time", "is_trading", "error", "status",
)
_TECHNICAL_FIELDS = (
    "code", "trend_status", "ma_alignment", "trend_strength", "current_price",
    "ma5", "ma10", "ma20", "ma30", "ma60", "ma120", "ma250", "bias_ma5",
    "bias_ma10", "bias_ma20", "volume_status", "volume_ratio_5d", "volume_trend",
    "support_ma5", "support_ma10", "support_levels", "resistance_levels",
    "macd_dif", "macd_dea", "macd_bar", "macd_status", "macd_signal",
    "rsi_6", "rsi_12", "rsi_14", "rsi14", "rsi_24", "rsi_status", "rsi_signal",
    "bollinger", "buy_signal", "signal_score", "signal_reasons", "risk_factors",
    "periods", "ma", "data_points", "above_ma_count", "total_ma_count",
    "period_days", "latest_volume", "avg_volume_5d", "avg_volume_20d",
    "volume_ratio_vs_5d", "volume_ratio_vs_20d", "volume_trend_pct",
    "price_volume_relation", "patterns", "summary", "error", "status",
)
_CHIP_FIELDS = (
    "stock_code", "code", "status", "date", "as_of", "latest_date", "source", "profit_ratio",
    "avg_cost", "concentration", "chip_concentration", "cost_90", "cost_70",
    "cost_90_low", "cost_90_high", "concentration_90",
    "cost_70_low", "cost_70_high", "concentration_70",
    "winner_rate", "support_price", "pressure_price", "error_summary", "error",
)
_BUSINESS_CONTEXT_FIELDS = (
    "status", "code", "name", "industry", "boards", "business_summary",
    "theme_clues", "broad_industries", "confidence", "as_of", "error",
)


def resolve_tool_etl_profile(tool_name: str) -> str:
    """Map every registered tool to a model-context ETL profile."""
    explicit = {
        "get_realtime_quote": "quote",
        "get_daily_history": "history",
        "get_chip_distribution": "chip",
        "get_analysis_context": "stock_info",
        "get_stock_info": "stock_info",
        "get_stock_business_context": "business_context",
        "get_portfolio_snapshot": "portfolio",
        "get_capital_flow": "capital_flow",
        "analyze_trend": "technical",
        "calculate_ma": "technical",
        "get_volume_analysis": "technical",
        "analyze_pattern": "technical",
        "analyze_price_structure": "price_structure",
        "search_stock_news": "news",
        "search_stock_prompt_intel": "news",
        "score_stock_news_sentiment": "news",
        "search_comprehensive_intel": "news",
        "search_stock_fundamentals": "news",
        "get_cls_telegraph_news": "news",
        "get_xueqiu_hot_news": "news",
        "get_macro_finance_news": "news",
        "get_market_sentiment_snapshot": "market_regime",
        "get_sentiment_heat_candidates": "candidate_discovery",
        "scan_global_risk_events": "news",
        "detect_market_regime": "market_regime",
        "get_regime_forward_probability": "market_regime",
        "get_symbol_regime_probability": "market_regime",
        "get_market_indices": "market_indices",
        "get_board_capital_flow": "market_flow",
        "get_sector_rankings": "market_flow",
        "discover_watchlist_candidates": "candidate_discovery",
        "get_skill_backtest_summary": "backtest",
        "get_strategy_backtest_summary": "backtest",
        "get_stock_backtest_summary": "backtest",
        "search_knowledge_graph": "knowledge_graph",
        "search_openinvest_news": "news",
        "submit_trade_plan": "trade_plan",
    }
    if tool_name in explicit:
        return explicit[tool_name]
    if tool_name.startswith("get_tushare_today_news") or tool_name in {
        "get_eastmoney_cjzc_daily",
        "get_tushare_announcements",
        "get_tushare_stock_alerts",
        "get_stock_disclosure_events",
        "get_tushare_reference_events",
    }:
        return "news"
    if tool_name.startswith("get_tushare_moneyflow") or tool_name in {
        "get_market_capital_flow",
        "get_northbound_capital_flow",
        "get_margin_trading_summary",
        "get_stockapi_hot_money_activity",
    }:
        return "market_flow"
    if tool_name.startswith("get_stockapi_"):
        return "market_flow"
    if tool_name.startswith("get_tushare_"):
        return "tushare_table"
    return "generic"


def _compact_keep_fields(
    payload: Dict[str, Any],
    fields: tuple[str, ...],
    *,
    include_errors: bool = False,
) -> Dict[str, Any]:
    out = {
        key: _compact_value_for_model(payload.get(key), depth=1)
        for key in fields
        if key in payload and payload.get(key) not in (None, "", [], {})
    }
    if include_errors:
        _copy_error_fields(payload, out)
    return _drop_empty(out)


def _copy_error_fields(payload: Dict[str, Any], out: Dict[str, Any]) -> None:
    for key in ("status", "error", "error_summary", "note", "message"):
        if payload.get(key) not in (None, "", [], {}):
            out[key] = _truncate_text(str(payload.get(key)), 360) if key in {"error", "error_summary", "note", "message"} else payload.get(key)
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        out["errors"] = [_truncate_text(str(item), 240) for item in errors[:3] if str(item).strip()]


def _copy_degradation_fields(payload: Dict[str, Any], out: Dict[str, Any]) -> None:
    status = str(payload.get("status") or "").strip().lower()
    degraded = status in {"stale", "failed", "error", "timeout", "unavailable"} or bool(
        payload.get("cache_hit") or payload.get("provider_errors") or payload.get("live_diagnostics")
    )
    for key in ("data_available", "cache_hit", "cache_age_seconds"):
        if key in payload and payload.get(key) is not None:
            out[key] = payload.get(key)
    provider_errors = payload.get("provider_errors")
    if isinstance(provider_errors, list) and provider_errors:
        out["provider_errors"] = [
            _truncate_text(str(item), 240)
            for item in provider_errors[:3]
            if str(item).strip()
        ]
    if not degraded:
        return
    for key in ("warnings", "live_diagnostics", "source_chain"):
        value = payload.get(key)
        if value not in (None, "", [], {}):
            out[key] = _compact_value_for_model(value, depth=2)


def _compact_chip_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = _compact_keep_fields(payload, _CHIP_FIELDS, include_errors=True)
    _copy_degradation_fields(payload, out)
    return _drop_empty(out)


def _compact_history_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = payload.get("data") if isinstance(payload.get("data"), list) else []
    closes = [_safe_number(item.get("close")) for item in data if isinstance(item, dict)]
    closes = [item for item in closes if item is not None]
    out = {
        "status": payload.get("status", "ok") if not payload.get("error") else "error",
        "code": payload.get("code"),
        "actual_records": payload.get("actual_records") or len(data),
        "partial_cache": payload.get("partial_cache") if payload.get("partial_cache") else None,
        "first_date": _pick_record_field(data, 0, "date"),
        "last_date": _pick_record_field(data, -1, "date"),
        "latest_bars": [_compact_market_row(item) for item in data[-8:] if isinstance(item, dict)],
        "close_summary": _numeric_series_summary(closes),
    }
    _copy_error_fields(payload, out)
    return _drop_empty(out)


def _compact_capital_flow_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only decision-bearing capital-flow facts for model context."""
    result = {
        "stock_code": payload.get("stock_code") or payload.get("code"),
        "status": payload.get("status"),
        "main_net_inflow": payload.get("main_net_inflow"),
        "main_inflow_5d": payload.get("main_inflow_5d") if payload.get("main_inflow_5d") is not None else payload.get("inflow_5d"),
        "main_inflow_10d": payload.get("main_inflow_10d") if payload.get("main_inflow_10d") is not None else payload.get("inflow_10d"),
        "net_inflow": payload.get("net_inflow"),
        "net_inflow_5d": payload.get("net_inflow_5d"),
        "net_inflow_10d": payload.get("net_inflow_10d"),
        "amount_unit": payload.get("amount_unit", "CNY"),
        "latest_date": payload.get("latest_date"),
        "selected_flow_source": payload.get("selected_flow_source"),
    }
    if payload.get("main_inflow_definition"):
        result["main_inflow_definition"] = payload.get("main_inflow_definition")
    if payload.get("net_inflow_definition"):
        result["net_inflow_definition"] = payload.get("net_inflow_definition")
    if payload.get("error"):
        result["error"] = payload.get("error")
    if payload.get("error_summary"):
        result["error_summary"] = payload.get("error_summary")
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        result["errors"] = [_truncate_text(str(item), 240) for item in errors[:3] if str(item).strip()]
    _copy_degradation_fields(payload, result)
    return _drop_empty(result)


def _compact_price_structure_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = {
        "code": payload.get("code"),
        "status": payload.get("status"),
        "period_days": payload.get("period_days"),
        "latest_bar": _compact_value_for_model(payload.get("latest_bar"), depth=1),
    }
    chan = payload.get("chan") if isinstance(payload.get("chan"), dict) else {}
    smc = payload.get("smc") if isinstance(payload.get("smc"), dict) else {}
    if chan:
        out["chan"] = _compact_keep_fields(
            chan,
            ("status", "pen_count", "center_count", "structure_summary", "signals", "latest_centers", "latest_pens", "unfinished_pen"),
        )
    if smc:
        out["smc"] = _compact_keep_fields(
            smc,
            ("status", "swing_count", "structure_summary", "bos", "choch", "latest_swings", "order_blocks", "fair_value_gaps"),
        )
    _copy_error_fields(payload, out)
    return _drop_empty(out)


def _compact_stock_info_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    fields = (
        "status", "code", "name", "industry", "area", "market", "list_date",
        "pe_ratio", "pb_ratio", "total_mv", "circ_mv", "belong_boards",
        "fundamental_context", "sector_rankings", "history_count", "latest_analysis",
        "error",
    )
    out = _compact_keep_fields(payload, fields, include_errors=True)
    boards = out.get("belong_boards")
    if isinstance(boards, list):
        out["belong_boards"] = [
            _compact_keep_fields(item, ("name", "code", "type", "change_pct", "rank")) if isinstance(item, dict) else item
            for item in boards[:8]
        ]
    return _drop_empty(out)


def _compact_table_payload(
    payload: Dict[str, Any],
    item_keys: tuple[str, ...] = ("items", "data", "records", "rows", "top", "bottom"),
) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key in (
        "status", "api_name", "stock_code", "code", "ts_code", "trade_date",
        "ann_date", "start_date", "end_date", "latest_date", "date", "total",
        "count", "summary", "error", "error_summary", "data_source",
        "ranking_market", "ranking_basis", "bottom_basis", "duration_ms",
    ):
        if key in payload and payload.get(key) not in (None, "", [], {}):
            out[key] = _compact_value_for_model(payload.get(key), depth=1)
    _copy_error_fields(payload, out)
    _copy_degradation_fields(payload, out)
    for key in item_keys:
        value = payload.get(key)
        if isinstance(value, list):
            out[key] = {
                "total": len(value),
                "items": [_compact_table_item(item) for item in value[:8] if isinstance(item, dict)],
            }
        elif isinstance(value, dict):
            compact_dict = {}
            for sub_key, sub_value in value.items():
                if isinstance(sub_value, list):
                    compact_dict[sub_key] = {
                        "total": len(sub_value),
                        "items": [_compact_table_item(item) for item in sub_value[:5] if isinstance(item, dict)],
                    }
                else:
                    compact_dict[sub_key] = _compact_value_for_model(sub_value, depth=1)
            out[key] = _drop_empty(compact_dict)
    return _drop_empty(out)


def _compact_table_item(item: Dict[str, Any]) -> Dict[str, Any]:
    skip = {"query", "params", "source_chain", "raw", "raw_text", "raw_html", "content_body"}
    compact: Dict[str, Any] = {}
    for key, value in item.items():
        if key in skip:
            continue
        if len(compact) >= 18:
            break
        compact[key] = _compact_value_for_model(value, depth=2)
    return _drop_empty(compact)


def _compact_news_payload(payload: Dict[str, Any], *, item_keys: tuple[str, ...]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key in (
        "status", "error", "errors", "stock_code", "code", "stock_name",
        "overall_sentiment", "sentiment", "summary", "risk_summary",
        "positive_summary", "latest_date", "as_of",
    ):
        if key in payload:
            out[key] = _compact_value_for_model(payload.get(key), depth=1)

    for key in item_keys:
        value = payload.get(key)
        if isinstance(value, list):
            out[key] = {
                "total": len(value),
                "items": [_compact_news_item(item) for item in value[:8] if isinstance(item, dict)],
            }
        elif isinstance(value, dict):
            out[key] = _compact_mapping_for_model(value, depth=1)
    return _drop_empty(out)


def _compact_market_regime_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    fields = (
        "status", "market", "index_code", "regime", "regime_label", "confidence",
        "trend", "volatility", "breadth", "liquidity", "risk_level", "as_of",
        "stock_code", "windows", "forward_probability", "path_profile",
        "reentry_reference", "sample_quality_summary", "low_confidence",
        "history_source", "history_records", "sample_count", "duration_ms",
        "brief", "summary", "signals", "warnings", "error",
    )
    return _compact_keep_fields(payload, fields, include_errors=True)


def _compact_candidate_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = _compact_keep_fields(
        payload,
        ("stage", "status", "candidate_count", "mode", "summary", "diagnostics", "error"),
        include_errors=True,
    )
    candidates = payload.get("candidates")
    if candidates is None and isinstance(payload.get("full"), dict):
        candidates = payload["full"].get("candidates")
    if isinstance(candidates, list):
        out["candidates"] = {
            "total": len(candidates),
            "items": [
                _compact_keep_fields(
                    item,
                    ("code", "name", "market", "setup_type", "primary_desk", "desks", "reason", "confidence", "flags", "risks"),
                )
                for item in candidates[:10]
                if isinstance(item, dict)
            ],
        }
    return _drop_empty(out)


def _compact_portfolio_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = _compact_keep_fields(
        payload,
        ("status", "account_id", "account_name", "as_of", "total_equity", "cash", "market_value", "pnl", "risk", "summary", "error"),
        include_errors=True,
    )
    positions = payload.get("positions")
    if isinstance(positions, list):
        out["positions"] = {
            "total": len(positions),
            "items": [
                _compact_keep_fields(
                    item,
                    ("symbol", "stock_code", "stock_name", "quantity", "cost_price", "market_price", "market_value", "pnl", "pnl_pct", "weight"),
                )
                for item in positions[:12]
                if isinstance(item, dict)
            ],
        }
    return _drop_empty(out)


def _compact_backtest_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    out = _compact_keep_fields(
        payload,
        ("status", "skill_id", "stock_code", "eval_window_days", "sample_count", "win_rate", "avg_return", "median_return", "max_drawdown", "summary", "error"),
        include_errors=True,
    )
    for key in ("items", "trades", "results", "top", "bottom"):
        value = payload.get(key)
        if isinstance(value, list):
            out[key] = {
                "total": len(value),
                "items": [_compact_table_item(item) for item in value[:8] if isinstance(item, dict)],
            }
    return _drop_empty(out)


def _compact_mapping_for_model(value: Dict[str, Any], *, depth: int) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, item in value.items():
        if _is_diagnostic_payload_key(key) and not _has_error_signal(key, item):
            continue
        if _is_raw_payload_key(key):
            out[key] = _raw_payload_marker(item)
            continue
        if key in {"data", "records", "rows", "items", "results", "sections", "tool_calls", "source_chain"}:
            out[key] = _compact_large_container(key, item, depth=depth + 1)
        else:
            out[key] = _compact_value_for_model(item, depth=depth + 1)
    return _drop_empty(out)


def _compact_large_container(key: str, value: Any, *, depth: int) -> Any:
    if isinstance(value, list):
        if all(isinstance(item, dict) for item in value):
            return {
                "total": len(value),
                "sample_head": [_compact_value_for_model(item, depth=depth + 1) for item in value[:3]],
                "sample_tail": [_compact_value_for_model(item, depth=depth + 1) for item in value[-3:]] if len(value) > 3 else [],
            }
        return {
            "total": len(value),
            "sample_head": [_compact_value_for_model(item, depth=depth + 1) for item in value[:5]],
        }
    if isinstance(value, dict):
        return _compact_mapping_for_model(value, depth=depth)
    return _compact_value_for_model(value, depth=depth)


def _compact_value_for_model(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return _truncate_text(value, 240)
    if isinstance(value, str):
        return _truncate_text(value, 700 if depth <= 1 else 360)
    if isinstance(value, dict):
        return _compact_mapping_for_model(value, depth=depth)
    if isinstance(value, list):
        if len(value) <= 8:
            return [_compact_value_for_model(item, depth=depth + 1) for item in value]
        return {
            "total": len(value),
            "sample_head": [_compact_value_for_model(item, depth=depth + 1) for item in value[:4]],
            "sample_tail": [_compact_value_for_model(item, depth=depth + 1) for item in value[-2:]],
        }
    return value


def _compact_market_row(row: Dict[str, Any]) -> Dict[str, Any]:
    keep = (
        "date", "time", "open", "high", "low", "close", "volume", "amount",
        "turnover_rate", "pct_chg", "change_pct", "ma5", "ma10", "ma20", "ma60",
    )
    return _drop_empty({key: row.get(key) for key in keep if key in row})


def _compact_news_item(item: Dict[str, Any]) -> Dict[str, Any]:
    keep = (
        "date", "publish_time", "time", "title", "summary", "source", "url",
        "sentiment", "risk_level", "event_type", "ann_date", "name",
    )
    return _drop_empty({
        key: _truncate_text(item.get(key), 260 if key in {"title", "summary", "name"} else 180)
        for key in keep
        if key in item
    })


def _numeric_series_summary(values: List[float]) -> Dict[str, Any]:
    if not values:
        return {}
    first = values[0]
    last = values[-1]
    return {
        "count": len(values),
        "first": round(first, 4),
        "last": round(last, 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "change_pct": round((last - first) / first * 100, 4) if first else None,
    }


def _pick_record_field(records: List[Any], index: int, field: str) -> Any:
    if not records:
        return None
    try:
        item = records[index]
    except IndexError:
        return None
    return item.get(field) if isinstance(item, dict) else None


def _safe_number(value: Any) -> Optional[float]:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None


def _truncate_text(value: Any, max_chars: int) -> Any:
    if not isinstance(value, str):
        return value
    if len(value) <= max_chars:
        return value
    return value[:max_chars] + f"...[truncated {len(value) - max_chars} chars]"


def _is_raw_payload_key(key: Any) -> bool:
    text = str(key or "").strip().lower()
    return text in {
        "blob",
        "raw_blob",
        "raw",
        "raw_text",
        "raw_html",
        "html",
        "content_body",
        "full_text",
        "article",
        "body",
    }


def _is_diagnostic_payload_key(key: Any) -> bool:
    text = str(key or "").strip().lower()
    return text in {
        "query",
        "params",
        "source_chain",
        "source_update",
        "cache_hit",
        "requested_days",
        "effective_days",
        "tool_calls",
        "transport",
        "provider",
        "duration_ms",
        "elapsed_ms",
    }


def _has_error_signal(key: Any, value: Any) -> bool:
    text = str(key or "").strip().lower()
    if text not in {"errors", "error", "error_summary"}:
        return False
    if isinstance(value, list):
        return any(str(item).strip() for item in value)
    return bool(value)


def _raw_payload_marker(value: Any) -> Dict[str, Any]:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return {
        "omitted_from_model": True,
        "length": len(text),
        "sha256_16": hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()[:16],
    }


def _drop_empty(value: Dict[str, Any]) -> Dict[str, Any]:
    return {
        key: item
        for key, item in value.items()
        if item not in (None, "", [], {})
    }


def _structured_trace_result(tool_name: str, result_str: str, *, research: bool = False) -> Any:
    """Return compact structured payloads for tools whose previews drive trace UI."""
    if research and tool_name == "get_tushare_financial_statements":
        # Preserve all three tables for the reviewer. The text preview often ends mid-income statement.
        try:
            blocks = json.loads(result_str).get("blocks", {})
            return {"blocks": {
                name: [row for row in block["items"][:8] if isinstance(row, dict)]
                for name, block in blocks.items()
                if name in {"income", "balancesheet", "cashflow"} and isinstance(block, dict)
                and block.get("status") == "ok" and isinstance(block.get("items"), list)
            }}
        except (AttributeError, TypeError, ValueError):
            return None
    if research and tool_name == "get_sector_rankings":
        try:
            data = json.loads(result_str)
            return {
                "top_sectors": data.get("top_sectors", [])[:20],
                "bottom_sectors": data.get("bottom_sectors", [])[:20],
                "ranking_basis": data.get("ranking_basis"),
                "status": data.get("status"),
                "data_source": data.get("data_source"),
            }
        except (AttributeError, TypeError, ValueError):
            return None
    if research and (tool_name in RECORD_TOOLS or tool_name in {"get_tushare_announcements", "get_tushare_financial_indicators"}):
        try:
            rows = json.loads(result_str).get("items") or []
            return {"items": [row for row in rows[:50] if isinstance(row, dict)]}
        except (AttributeError, TypeError, ValueError):
            return None
    research_tools = {"research_news", "research_returns", "get_cls_telegraph_news"} | _RESEARCH_PAGED_TOOLS
    if tool_name != "discover_watchlist_candidates" and not (research and tool_name in research_tools):
        return None
    try:
        return json.loads(result_str)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def _normalize_tool_stock_code(value: Any) -> Any:
    """Canonicalize stock code arguments so equivalent HK variants share one cache key."""
    if not isinstance(value, str):
        return value

    text = value.strip().upper()
    if not text:
        return text

    if text.endswith(".HK"):
        base = text[:-3]
        if base.isdigit() and 1 <= len(base) <= 5:
            return f"HK{base.zfill(5)}"

    if text.startswith("HK"):
        base = text[2:]
        if base.isdigit() and 1 <= len(base) <= 5:
            return f"HK{base.zfill(5)}"

    if text.isdigit() and len(text) == 5:
        return f"HK{text}"

    try:
        from data_provider.base import canonical_stock_code, normalize_stock_code

        return canonical_stock_code(normalize_stock_code(text))
    except Exception:
        return text


def _build_tool_cache_key(tool_name: str, arguments: Dict[str, Any]) -> Optional[str]:
    """Build a stable cache key for tool calls with normalized stock-code arguments."""
    if not isinstance(arguments, dict):
        return None

    normalized_args: Dict[str, Any] = {}
    for key, value in arguments.items():
        if key == "stock_code":
            normalized_args[key] = _normalize_tool_stock_code(value)
        else:
            normalized_args[key] = value

    try:
        payload = json.dumps(normalized_args, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return None
    return f"{tool_name}:{payload}"


def _is_non_retriable_tool_result(result: Any) -> bool:
    """Return True when a tool result explicitly tells the agent not to retry."""
    return (
        isinstance(result, dict)
        and bool(result.get("error"))
        and result.get("retriable") is False
    )


def _is_repeatable_tool_success(result: Any) -> bool:
    """Return True when an identical tool call can safely reuse this result."""
    if isinstance(result, dict) and result.get("retriable") is False:
        return True
    return not _is_failed_tool_result(result)


def _is_failed_tool_result(result: Any) -> bool:
    """Return True when a tool returned a structured failure payload."""
    if not isinstance(result, dict):
        return False
    if result.get("context_policy") == "compact_tool_fact_card" and isinstance(result.get("result"), dict):
        return _is_failed_tool_result(result["result"])

    status = str(result.get("status") or "").strip().lower()
    if status in {"failed", "error", "tool_failed", "timeout"}:
        return True
    if result.get("timeout") is True:
        return True
    if result.get("success") is False:
        return True
    if bool(result.get("error")) and result.get("status") != "not_supported":
        return True
    if status != "not_supported" and _result_has_errors(result):
        return not (status in {"ok", "partial"} and _has_effective_tool_data(result))
    return False


def _result_has_errors(result: Dict[str, Any]) -> bool:
    if result.get("error"):
        return True
    errors = result.get("errors")
    if isinstance(errors, list):
        return any(str(item).strip() for item in errors)
    return bool(errors)


def _has_effective_tool_data(result: Dict[str, Any]) -> bool:
    """Return True when a partial payload still contains usable evidence."""
    ignored_keys = {
        "status",
        "errors",
        "error",
        "error_summary",
        "note",
        "message",
        "stock_code",
        "code",
        "query",
        "source_chain",
        "amount_unit",
        "raw_amount_unit",
        "context_policy",
    }
    for key, value in result.items():
        if key in ignored_keys:
            continue
        if _contains_effective_value(value):
            return True
    return False


def _contains_effective_value(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, str) and value == "":
        return False
    if isinstance(value, dict):
        return any(_contains_effective_value(item) for item in value.values())
    if isinstance(value, (list, tuple, set)):
        return any(_contains_effective_value(item) for item in value)
    return True


def parse_dashboard_json(content: str) -> Optional[Dict[str, Any]]:
    """Extract and parse a Decision Dashboard JSON from agent text.

    Tries multiple strategies:
    1. Markdown code blocks (```json ... ```)
    2. Raw JSON parse
    3. ``json_repair`` library
    4. Brace-delimited substring
    """
    if not content:
        return None

    from json_repair import repair_json

    # Strategy 1: markdown code blocks
    json_blocks = re.findall(r"```(?:json)?\s*\n?(.*?)\n?```", content, re.DOTALL)
    if json_blocks:
        for block in json_blocks:
            parsed = _try_parse_json(block)
            if parsed is not None:
                return parsed
            parsed = _try_repair_json(block, repair_json)
            if parsed is not None:
                return parsed

    # Strategy 2: raw parse
    parsed = _try_parse_json(content)
    if parsed is not None:
        return parsed

    # Strategy 3: json_repair on full content
    parsed = _try_repair_json(content, repair_json)
    if parsed is not None:
        return parsed

    # Strategy 4: brace-delimited
    brace_start = content.find("{")
    brace_end = content.rfind("}")
    if brace_start >= 0 and brace_end > brace_start:
        candidate = content[brace_start : brace_end + 1]
        parsed = _try_parse_json(candidate)
        if parsed is not None:
            return parsed
        parsed = _try_repair_json(candidate, repair_json)
        if parsed is not None:
            return parsed

    logger.warning("Failed to parse dashboard JSON from agent response")
    return None


def try_parse_json(text: str) -> Optional[Dict[str, Any]]:
    """Best-effort JSON dict extraction from LLM text.

    Handles:
    1. Direct JSON parse
    2. Markdown code fences (```json ... ```)
    3. Brace-delimited substring
    4. ``json_repair`` fallback for slightly malformed JSON

    This is the shared utility that all agent ``post_process`` methods
    should use instead of duplicating the same logic.
    """
    if not text:
        return None

    candidates: List[str] = []
    cleaned = text.strip()
    if cleaned:
        candidates.append(cleaned)

    if cleaned.startswith("```"):
        unfenced = re.sub(r'^```(?:json)?\s*', '', cleaned)
        unfenced = re.sub(r'\s*```$', '', unfenced)
        if unfenced:
            candidates.append(unfenced.strip())

    fenced_blocks = re.findall(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    for block in fenced_blocks:
        block = block.strip()
        if block:
            candidates.append(block)

    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        snippet = text[start:end + 1].strip()
        if snippet:
            candidates.append(snippet)

    candidates.extend(_extract_balanced_json_objects(text))

    seen: set[str] = set()
    unique_candidates: List[str] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            unique_candidates.append(candidate)

    for candidate in unique_candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, ValueError):
            continue

    try:
        from json_repair import repair_json
    except Exception:
        repair_json = None

    if repair_json is not None:
        for candidate in unique_candidates:
            repaired = _try_repair_json(candidate, repair_json)
            if repaired is not None:
                return repaired

    return None


def _extract_balanced_json_objects(text: str) -> List[str]:
    """Extract standalone balanced JSON object candidates from mixed LLM text."""
    if not text:
        return []

    objects: List[str] = []
    start: Optional[int] = None
    depth = 0
    in_string = False
    escaped = False

    for index, char in enumerate(text):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
            continue
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
            continue
        if char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                objects.append(text[start:index + 1].strip())
                start = None

    # Prefer the final complete object first. LLMs often put examples or
    # discarded drafts before the answer, then the final JSON at the end.
    return list(reversed([item for item in objects if item]))


# Keep private alias used internally by parse_dashboard_json
_try_parse_json = try_parse_json


def _try_repair_json(text: str, repair_fn: Callable) -> Optional[Dict[str, Any]]:
    try:
        repaired = repair_fn(text)
        obj = json.loads(repaired)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _remaining_timeout_seconds(
    start_time: float,
    max_wall_clock_seconds: Optional[float],
) -> Optional[float]:
    """Return remaining wall-clock budget in seconds, or None when disabled."""
    if max_wall_clock_seconds is None or max_wall_clock_seconds <= 0:
        return None
    return max(0.0, float(max_wall_clock_seconds) - (time.time() - start_time))


def _build_timeout_result(
    *,
    start_time: float,
    max_wall_clock_seconds: float,
    step: int,
    tool_calls_log: List[Dict[str, Any]],
    total_tokens: int,
    provider_used: str,
    models_used: List[str],
    messages: List[Dict[str, Any]],
) -> RunLoopResult:
    elapsed = time.time() - start_time
    return RunLoopResult(
        success=False,
        content="",
        tool_calls_log=tool_calls_log,
        total_steps=step,
        total_tokens=total_tokens,
        provider=provider_used,
        models_used=models_used,
        error=f"Agent timed out after {elapsed:.2f}s (limit: {max_wall_clock_seconds:.2f}s)",
        messages=messages,
    )


def _build_budget_guard_result(
    *,
    start_time: float,
    step: int,
    tool_calls_log: List[Dict[str, Any]],
    total_tokens: int,
    provider_used: str,
    models_used: List[str],
    messages: List[Dict[str, Any]],
    remaining_timeout_s: float,
    min_step_budget_s: float,
) -> RunLoopResult:
    elapsed = time.time() - start_time
    return RunLoopResult(
        success=False,
        content="",
        tool_calls_log=tool_calls_log,
        total_steps=step,
        total_tokens=total_tokens,
        provider=provider_used,
        models_used=models_used,
        error=(
            "Agent step skipped due to insufficient budget: "
            f"{remaining_timeout_s:.2f}s remaining, minimum {min_step_budget_s:.1f}s required"
        ),
        messages=messages,
    )


def _is_watchlist_scan_without_candidates(messages: List[Dict[str, Any]]) -> bool:
    """Return True when Planner says watchlist_scan but no candidate tool ran yet."""
    combined = "\n".join(str(msg.get("content") or "") for msg in messages if isinstance(msg, dict))
    return (
        '"intent": "watchlist_scan"' in combined
        and '"target_symbols": []' in combined
        and "discover_watchlist_candidates" in combined
        and not any(
            isinstance(msg, dict)
            and msg.get("role") == "tool"
            and str(msg.get("name") or "").split(":", 1)[-1] == "discover_watchlist_candidates"
            for msg in messages
        )
    )


def _planned_tools_missing_before_final(messages: List[Dict[str, Any]]) -> List[str]:
    """Return planned core tools that have not produced a tool result yet."""
    planned = _extract_planned_core_tools(messages)
    if not planned:
        return []

    completed: set[str] = set()
    attempted: set[str] = set()
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        name = str(message.get("name") or "").strip()
        if not name:
            continue
        attempted.add(name)
        result = _parse_tool_content(message.get("content"))
        if not _is_failed_tool_result(result):
            completed.add(name)

    return [name for name in planned if name not in completed and name not in attempted]


def _extract_planned_core_tools(messages: List[Dict[str, Any]]) -> List[str]:
    """Extract must-run core tools from the deterministic planner block."""
    combined = "\n".join(str(message.get("content") or "") for message in messages[:3] if isinstance(message, dict))
    planner = _extract_json_object_after_marker(combined, "Planner 工具执行计划")
    if not isinstance(planner, dict):
        return []

    core_capabilities = {
        "realtime_quote",
        "technical_analysis",
        "fundamental_analysis",
        "chip_distribution",
        "capital_flow",
        "news_event",
        "regime_detection",
    }
    optional_tools = {
        "get_market_capital_flow",
        "get_northbound_capital_flow",
        "get_margin_trading_summary",
        "search_comprehensive_intel",
        "get_market_indices",
        "get_sector_rankings",
    }

    tools: List[str] = []
    for item in planner.get("tool_execution_plan") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("capability") or "").strip() not in core_capabilities:
            continue
        for tool in item.get("tools") or []:
            name = str(tool or "").strip()
            if name and name not in optional_tools and name not in tools:
                tools.append(name)
    return tools


def _extract_json_object_after_marker(text: str, marker: str) -> Optional[Dict[str, Any]]:
    index = text.find(marker)
    if index < 0:
        return None
    start = text.find("{", index)
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for pos in range(start, len(text)):
        ch = text[pos]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    parsed = json.loads(text[start:pos + 1])
                except (TypeError, ValueError, json.JSONDecodeError):
                    return None
                return parsed if isinstance(parsed, dict) else None
    return None


def _parse_tool_content(content: Any) -> Any:
    if not isinstance(content, str):
        return content
    try:
        return json.loads(content)
    except (TypeError, ValueError, json.JSONDecodeError):
        return content


def _build_watchlist_discovery_guard_result(
    *,
    step: int,
    tool_calls_log: List[Dict[str, Any]],
    total_tokens: int,
    provider_used: str,
    models_used: List[str],
    messages: List[Dict[str, Any]],
) -> RunLoopResult:
    return RunLoopResult(
        success=False,
        content="",
        tool_calls_log=tool_calls_log,
        total_steps=step,
        total_tokens=total_tokens,
        provider=provider_used,
        models_used=models_used,
        error=(
            "watchlist_scan requires discover_watchlist_candidates before final answer "
            "when target_symbols is empty."
        ),
        messages=messages,
    )


def _build_finalization_guard_message(tool_calls_log: List[Dict[str, Any]]) -> str:
    """Build the last-step instruction that stops further tool calls."""
    successful = sum(1 for call in tool_calls_log if isinstance(call, dict) and call.get("success") is not False)
    failed = len(tool_calls_log) - successful
    return (
        "[系统审计] 已到达 Agent 工具预算最后一步。"
        "现在必须停止继续调用工具，基于已有工具结果输出最终报告。"
        f"当前已有工具记录 {len(tool_calls_log)} 条，其中成功 {successful} 条、失败或降级 {failed} 条。"
        "如果证据不足，请明确标注 missing_evidence / tool_failed，并给出 wait / monitor / insufficient_data "
        "等保守结论；不要再请求任何工具。"
    )


def _tool_budget_phase(step: int, max_steps: int) -> str:
    """Return the current tool-budget phase for a zero-based step index."""
    if max_steps <= 1 or step >= max_steps - 1:
        return "final"
    progress = (step + 1) / max_steps
    if progress >= 0.8:
        return "critical"
    if progress >= 0.6:
        return "conserve"
    return "normal"


def _effective_tool_wait_timeout(tool_calls, configured_timeout: Optional[float]) -> Optional[float]:
    """Return runner wait timeout, widening only known diagnostic-heavy tools."""
    try:
        timeout = float(configured_timeout) if configured_timeout and configured_timeout > 0 else None
    except Exception:
        timeout = None
    required_floor = 0.0
    for call in tool_calls or []:
        required_floor = max(
            required_floor,
            _HEAVY_TOOL_TIMEOUT_FLOOR_SECONDS.get(str(getattr(call, "name", "") or ""), 0.0),
        )
    if required_floor <= 0:
        return timeout
    if timeout is None:
        return required_floor
    return max(timeout, required_floor)


def _build_tool_budget_message(
    *,
    step: int,
    max_steps: int,
    phase: str,
    tool_calls_log: List[Dict[str, Any]],
) -> str:
    """Tell the model how much tool budget remains and how to spend it."""
    remaining_after_this = max(max_steps - step - 1, 0)
    called_tools = [
        str(call.get("tool"))
        for call in tool_calls_log
        if isinstance(call, dict) and call.get("tool")
    ]
    unique_tools = list(dict.fromkeys(called_tools))
    prefix = (
        f"[系统预算] 当前是第 {step + 1}/{max_steps} 轮，"
        f"本轮之后还剩 {remaining_after_this} 轮。"
        f"已调用工具 {len(tool_calls_log)} 次"
        + (f"，涉及：{', '.join(unique_tools[-8:])}。" if unique_tools else "。")
    )
    if phase == "conserve":
        return (
            prefix
            + "现在进入工具节约阶段。只有当新增工具会改变最终动作、补齐主维度关键缺口或验证强反证时才调用；"
            "不要扩展辅助维度，不要重复调用同一工具同一参数。若主维度证据已足够，请直接综合。"
        )
    if phase == "critical":
        return (
            prefix
            + "现在进入关键预算阶段。除非缺少会阻断 open/buy/sell 的硬证据，否则必须停止扩展取数并准备最终结论；"
            "如继续调用工具，必须只调用一个最关键工具。辅助信息缺失应写入 missing_evidence，而不是继续取数。"
        )
    return prefix + "请继续遵守最小必要工具原则。"


# ============================================================
# Core loop
# ============================================================

def run_agent_loop(
    *,
    messages: List[Dict[str, Any]],
    tool_registry: ToolRegistry,
    llm_adapter: LLMToolAdapter,
    max_steps: int = 10,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
    thinking_labels: Optional[Dict[str, str]] = None,
    max_wall_clock_seconds: Optional[float] = None,
    tool_call_timeout_seconds: Optional[float] = None,
    tool_argument_guard: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
    research: bool = False,
    research_step: Optional[Callable] = None,
) -> RunLoopResult:
    """Execute the ReAct LLM ↔ tool loop.

    This is the *single shared implementation* of the agent execution loop.
    Both the legacy ``AgentExecutor`` and any future multi-agent runner
    should delegate here.

    Args:
        messages: The initial message list (system + user + optional history).
                  **Mutated in-place** — tool results are appended.
        tool_registry: Registry of callable tools.
        llm_adapter: LLM backend (handles multi-provider fallback).
        max_steps: Maximum number of LLM round-trips.
        progress_callback: Optional callback receiving progress dicts.
        thinking_labels: Override map of tool_name → friendly label.
        max_wall_clock_seconds: Optional overall timeout budget for the loop.
        tool_call_timeout_seconds: Optional timeout for one parallel tool batch.
        research_step: Optional research-only callback yielding the tools and instruction for this turn.

    Returns:
        A :class:`RunLoopResult` with the final content, stats, and the
        (mutated) messages list.
    """
    labels = thinking_labels or _THINKING_TOOL_LABELS
    tool_decls = tool_registry.to_openai_tools()

    start_time = time.time()
    tool_calls_log: List[Dict[str, Any]] = []
    non_retriable_tool_results: Dict[str, str] = {}
    repeat_tool_results: Dict[str, str] = {}
    total_tokens = 0
    provider_used = ""
    models_used: List[str] = []

    # Minimum seconds needed for a meaningful LLM round-trip.  If the
    # remaining budget is positive but below this threshold, the step will
    # almost certainly timeout mid-call, wasting a billed request.  Only
    # enforced from step 2 onwards so the first step always gets a chance
    # even when the total budget is small.
    _MIN_STEP_BUDGET_S = 8.0

    for step in range(max_steps):
        remaining_timeout = _remaining_timeout_seconds(start_time, max_wall_clock_seconds)
        timeout_exhausted = remaining_timeout is not None and remaining_timeout <= 0
        budget_guard_triggered = (
            not timeout_exhausted
            and remaining_timeout is not None
            and step > 0
            and remaining_timeout <= _MIN_STEP_BUDGET_S
        )
        if timeout_exhausted or budget_guard_triggered:
            if budget_guard_triggered:
                logger.warning(
                    "Agent budget too low for step %d (%.1fs remaining, min %.1fs)",
                    step + 1,
                    remaining_timeout,
                    _MIN_STEP_BUDGET_S,
                )
                return _build_budget_guard_result(
                    start_time=start_time,
                    step=step,
                    tool_calls_log=tool_calls_log,
                    total_tokens=total_tokens,
                    provider_used=provider_used,
                    models_used=models_used,
                    messages=messages,
                    remaining_timeout_s=remaining_timeout,
                    min_step_budget_s=_MIN_STEP_BUDGET_S,
                )

            if remaining_timeout <= 0:
                logger.warning("Agent timed out before step %d", step + 1)
            return _build_timeout_result(
                start_time=start_time,
                max_wall_clock_seconds=float(max_wall_clock_seconds),
                step=step,
                tool_calls_log=tool_calls_log,
                total_tokens=total_tokens,
                provider_used=provider_used,
                models_used=models_used,
                messages=messages,
            )

        logger.info("Agent step %d/%d", step + 1, max_steps)
        budget_phase = _tool_budget_phase(step, max_steps)
        force_final_answer = budget_phase == "final" and bool(tool_calls_log)
        active_registry = tool_registry
        staged = research and research_step is not None
        if staged:
            active_registry, instruction = research_step(tool_calls_log, max_steps - step)
            tool_decls = active_registry.to_openai_tools()
            force_final_answer = not tool_decls
            messages.append({"role": "user", "content": instruction})
        elif force_final_answer:
            logger.warning(
                "Agent reached final step with %d tool result(s); forcing final synthesis",
                len(tool_calls_log),
            )
            messages.append({
                "role": "user",
                "content": ("请停止调用工具，按原问题交付回答，明确无法核实的部分。" if research
                            else _build_finalization_guard_message(tool_calls_log)),
            })
        elif not research and budget_phase in {"conserve", "critical"} and tool_calls_log:
            logger.info(
                "Agent entering %s tool-budget phase at step %d/%d",
                budget_phase,
                step + 1,
                max_steps,
            )
            messages.append({
                "role": "user",
                "content": _build_tool_budget_message(
                    step=step,
                    max_steps=max_steps,
                    phase=budget_phase,
                    tool_calls_log=tool_calls_log,
                ),
            })

        # --- progress: thinking ---
        if progress_callback:
            if not tool_calls_log:
                thinking_msg = "正在制定分析路径..."
            elif force_final_answer:
                thinking_msg = "工具预算即将耗尽，正在基于已有证据生成最终结论..."
            else:
                last_tool = tool_calls_log[-1].get("tool", "")
                label = labels.get(last_tool, last_tool)
                thinking_msg = f"「{label}」已完成，继续深入分析..."
            progress_callback({"type": "thinking", "step": step + 1, "message": thinking_msg})

        # --- LLM call ---
        response = llm_adapter.call_with_tools(
            messages,
            [] if force_final_answer else tool_decls,
            timeout=remaining_timeout,
        )
        provider_used = response.provider
        total_tokens += (response.usage or {}).get("total_tokens", 0)
        m = getattr(response, "model", "") or response.provider
        if m and m != "error":
            models_used.append(m)
        model_for_usage = m or response.provider
        if model_for_usage and model_for_usage != "error" and response.usage:
            _persist_usage(response.usage, model_for_usage, call_type="agent")

        remaining_timeout = _remaining_timeout_seconds(start_time, max_wall_clock_seconds)
        if remaining_timeout is not None and remaining_timeout <= 0:
            logger.warning("Agent timed out after LLM call at step %d", step + 1)
            return _build_timeout_result(
                start_time=start_time,
                max_wall_clock_seconds=float(max_wall_clock_seconds),
                step=step + 1,
                tool_calls_log=tool_calls_log,
                total_tokens=total_tokens,
                provider_used=provider_used,
                models_used=models_used,
                messages=messages,
            )

        if response.tool_calls and force_final_answer:
            logger.warning("Agent requested tools during forced final synthesis at step %d", step + 1)
            return RunLoopResult(
                success=False,
                content="",
                tool_calls_log=tool_calls_log,
                total_steps=step + 1,
                total_tokens=total_tokens,
                provider=provider_used,
                models_used=models_used,
                error=(
                    f"Agent exceeded max steps ({max_steps}) after refusing to finalize from existing evidence. "
                    "The runner already disabled further tool calls on the final step."
                ),
                messages=messages,
            )

        if staged and not force_final_answer:
            # Keep valid siblings when a model mixes stages in one parallel batch.
            response.tool_calls = [tc for tc in response.tool_calls or []
                                   if tc.name.split(":")[-1] in active_registry]
            if hasattr(research_step, "prepare_batch"):
                before = len(response.tool_calls)
                response.tool_calls = research_step.prepare_batch(
                    tool_calls_log, response.tool_calls, max_steps - step, active_registry)
                if not before:
                    response.content = None
            if not response.tool_calls:
                # A premature draft or an out-of-stage request cannot advance the evidence state.
                messages.append({"role": "user", "content": "本步未执行。请仅调用当前阶段开放的工具，不要跳过核查。"})
                continue

        if response.tool_calls:
            # ---- tool execution branch ----
            response.tool_calls = _apply_tool_argument_guard(response.tool_calls, tool_argument_guard)
            logger.info(
                "Agent requesting %d tool call(s): %s",
                len(response.tool_calls),
                [tc.name for tc in response.tool_calls],
            )

            # Append assistant message (with tool_calls) to history
            assistant_msg: Dict[str, Any] = {
                "role": "assistant",
                "content": response.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "name": tc.name,
                        "arguments": tc.arguments,
                        **({"thought_signature": tc.thought_signature} if tc.thought_signature is not None else {}),
                    }
                    for tc in response.tool_calls
                ],
            }
            if response.reasoning_content is not None:
                assistant_msg["reasoning_content"] = response.reasoning_content
            messages.append(assistant_msg)

            # Execute tools (parallel when > 1)
            effective_tool_timeout = _effective_tool_wait_timeout(
                response.tool_calls,
                tool_call_timeout_seconds,
            )
            if remaining_timeout is not None:
                effective_tool_timeout = min(
                    remaining_timeout,
                    effective_tool_timeout if effective_tool_timeout and effective_tool_timeout > 0 else remaining_timeout,
                )
            tool_results = _execute_tools(
                response.tool_calls,
                active_registry,
                step + 1,
                progress_callback,
                tool_calls_log,
                non_retriable_tool_results,
                repeat_tool_results,
                tool_wait_timeout_seconds=effective_tool_timeout,
                research=research,
            )

            # Append tool results preserving original call order
            tc_order = {tc.id: i for i, tc in enumerate(response.tool_calls)}
            tool_results.sort(key=lambda x: tc_order.get(x["tc"].id, 0))
            for tr in tool_results:
                messages.append(
                    {
                        "role": "tool",
                        "name": tr["tc"].name,
                        "tool_call_id": tr["tc"].id,
                        "content": tr["model_result_str"],
                    }
                )

            remaining_timeout = _remaining_timeout_seconds(start_time, max_wall_clock_seconds)
            if remaining_timeout is not None and remaining_timeout <= 0:
                logger.warning("Agent timed out after tool execution at step %d", step + 1)
                return _build_timeout_result(
                    start_time=start_time,
                    max_wall_clock_seconds=float(max_wall_clock_seconds),
                    step=step + 1,
                    tool_calls_log=tool_calls_log,
                    total_tokens=total_tokens,
                    provider_used=provider_used,
                    models_used=models_used,
                    messages=messages,
                )

        else:
            # ---- final answer branch ----
            if _is_watchlist_scan_without_candidates(messages):
                logger.warning(
                    "Agent tried to finish watchlist_scan before candidate discovery at step %d",
                    step + 1,
                )
                messages.append({
                    "role": "user",
                    "content": (
                        "[系统审计] 当前是 watchlist_scan 且 target_symbols 为空。"
                        "必须先调用 discover_watchlist_candidates 生成候选股池，"
                        "再对候选调用行情、技术、消息和资金工具。不得直接输出最终选股报告。"
                    ),
                })
                if step + 1 >= max_steps:
                    return _build_watchlist_discovery_guard_result(
                        step=step + 1,
                        tool_calls_log=tool_calls_log,
                        total_tokens=total_tokens,
                        provider_used=provider_used,
                        models_used=models_used,
                        messages=messages,
                    )
                continue

            missing_planned_tools = _planned_tools_missing_before_final(messages)
            if missing_planned_tools:
                logger.warning(
                    "Agent tried to finish before planned core tools ran at step %d: %s",
                    step + 1,
                    missing_planned_tools,
                )
                messages.append({
                    "role": "user",
                    "content": (
                        "[系统审计] Planner 工具执行计划中的核心工具尚未执行："
                        f"{', '.join(missing_planned_tools)}。"
                        "请继续调用这些工具补齐证据；如果某个工具不可用或失败，必须先获得工具失败结果，"
                        "再在最终报告中明确缺失原因、影响和保守降级结论。"
                    ),
                })
                if step + 1 >= max_steps:
                    return RunLoopResult(
                        success=False,
                        content="",
                        tool_calls_log=tool_calls_log,
                        total_steps=step + 1,
                        total_tokens=total_tokens,
                        provider=provider_used,
                        models_used=models_used,
                        error=(
                            "planning_execute requires planned core tools before final answer: "
                            + ", ".join(missing_planned_tools)
                        ),
                        messages=messages,
                    )
                continue

            logger.info(
                "Agent completed in %d steps (%.1fs, %d tokens)",
                step + 1,
                time.time() - start_time,
                total_tokens,
            )
            if progress_callback:
                progress_callback({"type": "generating", "step": step + 1, "message": "正在生成最终分析..."})

            final_content = response.content or ""
            is_error = response.provider == "error"

            return RunLoopResult(
                success=not is_error and bool(final_content),
                content=final_content if not is_error else "",
                tool_calls_log=tool_calls_log,
                total_steps=step + 1,
                total_tokens=total_tokens,
                provider=provider_used,
                models_used=models_used,
                error=final_content if is_error else None,
                messages=messages,
            )

    # Max steps exceeded
    logger.warning("Agent hit max steps (%d)", max_steps)
    return RunLoopResult(
        success=False,
        content="",
        tool_calls_log=tool_calls_log,
        total_steps=max_steps,
        total_tokens=total_tokens,
        provider=provider_used,
        models_used=models_used,
        error=f"Agent exceeded max steps ({max_steps}). Try increasing AGENT_MAX_STEPS if analysis tasks are complex.",
        messages=messages,
    )


# ============================================================
# Tool argument guard
# ============================================================

def _apply_tool_argument_guard(
    tool_calls,
    guard: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]],
):
    if guard is None:
        return tool_calls

    guarded = []
    for call in tool_calls:
        arguments = dict(getattr(call, "arguments", {}) or {})
        try:
            next_arguments = guard(call.name, arguments)
        except Exception as exc:
            logger.warning("Tool argument guard failed for %s: %s", call.name, exc)
            next_arguments = arguments
        call.arguments = dict(next_arguments or {})
        guarded.append(call)
    return guarded


# ============================================================
# Internal tool execution
# ============================================================

def _execute_tools(
    tool_calls,
    tool_registry: ToolRegistry,
    step: int,
    progress_callback: Optional[Callable],
    tool_calls_log: List[Dict[str, Any]],
    non_retriable_tool_results: Optional[Dict[str, str]] = None,
    repeat_tool_results: Optional[Dict[str, str]] = None,
    tool_wait_timeout_seconds: Optional[float] = None,
    research: bool = False,
) -> List[Dict[str, Any]]:
    """Execute one or more tool calls, returning ordered result dicts.

    Single tools run inline; multiple tools run in parallel threads.
    """

    def _exec_single(tc_item):
        t0 = time.time()
        cache_key = _build_tool_cache_key(tc_item.name, tc_item.arguments)

        if cache_key and non_retriable_tool_results is not None and cache_key in non_retriable_tool_results:
            dur = round(time.time() - t0, 2)
            logger.info(
                "Tool '%s' skipped via non-retriable cache for arguments=%s",
                tc_item.name,
                tc_item.arguments,
            )
            return tc_item, non_retriable_tool_results[cache_key], False, dur, True
        if cache_key and repeat_tool_results is not None and cache_key in repeat_tool_results:
            dur = round(time.time() - t0, 2)
            logger.info(
                "Tool '%s' reused cached result for repeated arguments=%s",
                tc_item.name,
                tc_item.arguments,
            )
            return tc_item, repeat_tool_results[cache_key], True, dur, True

        try:
            res = tool_registry.execute(tc_item.name, **tc_item.arguments)
            res_str = serialize_tool_result(res)
            ok = not _is_failed_tool_result(res)
            if cache_key and non_retriable_tool_results is not None and _is_non_retriable_tool_result(res):
                non_retriable_tool_results[cache_key] = res_str
            if cache_key and repeat_tool_results is not None and _is_repeatable_tool_success(res):
                repeat_tool_results[cache_key] = res_str
        except Exception as e:
            res_str = json.dumps({"error": str(e)})
            ok = False
            logger.warning("Tool '%s' failed: %s", tc_item.name, e)
        dur = round(time.time() - t0, 2)
        return tc_item, res_str, ok, dur, False

    results: List[Dict[str, Any]] = []

    if len(tool_calls) == 1:
        tc = tool_calls[0]
        if progress_callback:
            progress_callback({
                "type": "tool_start",
                "step": step,
                "tool": tc.name,
                "arguments": tc.arguments,
            })
        timeout_triggered = False
        if tool_wait_timeout_seconds and tool_wait_timeout_seconds > 0:
            pool = ThreadPoolExecutor(max_workers=1)
            ctx = contextvars.copy_context()
            try:
                future = pool.submit(ctx.run, _exec_single, tc)
                try:
                    _, result_str, success, dur, cached = future.result(timeout=tool_wait_timeout_seconds)
                except FuturesTimeoutError:
                    timeout_triggered = True
                    future.cancel()
                    timeout_label = f"{tool_wait_timeout_seconds:.2f}s"
                    logger.warning("Tool '%s' timed out after %s at step %d", tc.name, timeout_label, step)
                    result_str = json.dumps({
                        "error": f"Tool execution timed out after {timeout_label}",
                        "timeout": True,
                    })
                    success = False
                    dur = round(tool_wait_timeout_seconds, 2)
                    cached = False
            finally:
                pool.shutdown(wait=not timeout_triggered, cancel_futures=timeout_triggered)
        else:
            _, result_str, success, dur, cached = _exec_single(tc)
        log_entry = {
            "step": step, "tool": tc.name, "arguments": tc.arguments,
            "success": success, "duration": dur, "result_length": len(result_str),
            "cached": cached, "result_preview": _preview_tool_result(result_str),
        }
        if research:
            from src.agent.research_catalog import summarize_result
            log_entry["research_evidence"] = summarize_result(log_entry, result_str)
        structured_result = _structured_trace_result(tc.name, result_str, research=research)
        if structured_result is not None:
            log_entry["result_json"] = structured_result
        if tool_wait_timeout_seconds and tool_wait_timeout_seconds > 0 and not success:
            try:
                if json.loads(result_str).get("timeout") is True:
                    log_entry["timeout"] = True
            except (TypeError, ValueError, json.JSONDecodeError):
                pass
        model_result_str = compact_tool_result_for_model(tc.name, result_str, research=research)
        log_entry["model_result_length"] = len(model_result_str)
        log_entry["context_policy"] = "compact_tool_fact_card"
        tool_calls_log.append(log_entry)
        if progress_callback:
            progress_callback({"type": "tool_done", **log_entry})
        results.append({"tc": tc, "result_str": result_str, "model_result_str": model_result_str})
    else:
        for tc in tool_calls:
            if progress_callback:
                progress_callback({
                    "type": "tool_start",
                    "step": step,
                    "tool": tc.name,
                    "arguments": tc.arguments,
                })

        pool = ThreadPoolExecutor(max_workers=min(len(tool_calls), 32))
        timeout_triggered = False
        try:
            futures = {pool.submit(contextvars.copy_context().run, _exec_single, tc): tc for tc in tool_calls}
            if tool_wait_timeout_seconds and tool_wait_timeout_seconds > 0:
                done, pending = wait(futures, timeout=tool_wait_timeout_seconds)
            else:
                done, pending = wait(futures)
            for future in done:
                tc_item, result_str, success, dur, cached = future.result()
                log_entry = {
                    "step": step, "tool": tc_item.name, "arguments": tc_item.arguments,
                    "success": success, "duration": dur, "result_length": len(result_str),
                    "cached": cached, "result_preview": _preview_tool_result(result_str),
                }
                if research:
                    from src.agent.research_catalog import summarize_result
                    log_entry["research_evidence"] = summarize_result(log_entry, result_str)
                structured_result = _structured_trace_result(tc_item.name, result_str, research=research)
                if structured_result is not None:
                    log_entry["result_json"] = structured_result
                model_result_str = compact_tool_result_for_model(tc_item.name, result_str, research=research)
                log_entry["model_result_length"] = len(model_result_str)
                log_entry["context_policy"] = "compact_tool_fact_card"
                tool_calls_log.append(log_entry)
                if progress_callback:
                    progress_callback({"type": "tool_done", **log_entry})
                results.append({"tc": tc_item, "result_str": result_str, "model_result_str": model_result_str})
            if pending:
                timeout_triggered = True
                timeout_label = (
                    f"{tool_wait_timeout_seconds:.2f}s"
                    if tool_wait_timeout_seconds is not None
                    else "the configured limit"
                )
                logger.warning("Tool batch timed out after %s at step %d", timeout_label, step)
                for future in pending:
                    tc_item = futures[future]
                    future.cancel()
                    result_str = json.dumps({
                        "error": f"Tool execution timed out after {timeout_label}",
                        "timeout": True,
                    })
                    model_result_str = compact_tool_result_for_model(tc_item.name, result_str, research=research)
                    log_entry = {
                        "step": step,
                        "tool": tc_item.name,
                        "arguments": tc_item.arguments,
                        "success": False,
                        "duration": round(tool_wait_timeout_seconds or 0.0, 2),
                        "result_length": len(result_str),
                        "model_result_length": len(model_result_str),
                        "context_policy": "compact_tool_fact_card",
                        "cached": False,
                        "timeout": True,
                        "result_preview": _preview_tool_result(result_str),
                    }
                    if progress_callback:
                        progress_callback({"type": "tool_done", **log_entry})
                    tool_calls_log.append(log_entry)
                    results.append({"tc": tc_item, "result_str": result_str, "model_result_str": model_result_str})
        finally:
            pool.shutdown(wait=not timeout_triggered, cancel_futures=timeout_triggered)

    return results
