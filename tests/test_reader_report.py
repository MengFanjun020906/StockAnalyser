import re
from types import SimpleNamespace

import pytest

from src.agent.debate import _build_judge_retry_prompt, _compact_judge_context
from src.agent.reader_report import reader_quality, render_reader_report


REPORT = """样本公司
## 多维证据
### 技术面
- 跌破MA5，MA10仍有支撑。
### 资金面
- 主力净流出 -2.25 亿元；5 日主力累计 +0.86 亿元。
### 基本面
- EPS 为负、ROE为负。
## 确定性价格计划
- 计划状态：仅观察
- 标的与基准日：`000001` · `2026-12-11`
- 当前状态：仅观察，不执行
- 当前限制：MISSING_HISTORICAL_CHIP_SNAPSHOT；RISK_REWARD_BELOW_MINIMUM
### 观察场景一
- 入场区间：5.40 元 - 5.52 元
- 有效期：五个交易日
### 观察场景二
- 入场区间：5.64 元 - 5.72 元
- 场景已失效
"""


@pytest.fixture
def debate():
    return {
        "success": True, "intent": "entry_analysis",
        "primary_thesis": {"action": "wait", "summary": "均线仍有支撑", "failure_conditions": ["跌破前低"]},
        "opposing_thesis": {"summary": "放量下跌、单日流出吞掉5日流入", "primary_challenges": ["支撑未经验证"]},
        "judge_decision": {
            "winner": "opposing", "final_action": "reject", "decision_summary": "未通过风控",
            "risk_controls": ["等资金转强"], "accepted_arguments": ["下跌放量"],
            "rejected_arguments": ["缺乏企稳证据"],
        },
    }


def test_observation_reader_view(debate):
    brief = render_reader_report(REPORT, debate, "样本公司")
    assert brief.startswith("## 样本公司 · 本轮不参与")
    assert not re.search("[a-zA-Z]", brief)
    for text in ("等待确认", "下跌放量", "缺乏企稳证据", "跌破前低", "等资金转强", "5日均线",
                 "五个交易日", "5.40 元 - 5.52", "净流出 2.25", "+0.86", "历史筹码", "每股收益"):
        assert text in brief
    assert not any(text in brief for text in ("5.72", "入场区间", "吞掉"))


def test_actionable_preserves_execution_fields(debate):
    plan = REPORT.replace("仅观察，不执行", "等待技术确认").replace("观察场景一", "主场景")
    plan = plan.replace("### 观察场景二", "- 止损价：4.90\n- 仓位上限：10%\n- 第一目标：6.25\n"
                       "- 确认规则：recent_zone_touch\n### 观察场景二")
    result = render_reader_report(plan, debate)
    assert result.startswith("## 等待技术确认")
    for token in ("4.90", "10%", "6.25", "近期触及区间", "入场区间"):
        assert token in result


def test_other_reports(debate):
    for intent in ("position_review", "watchlist_scan"):
        doc = "## 研究结论\n\n首选 000001，备选 000002。ROE 回升。\n\n## 风险\n仓位上限10%"
        result = render_reader_report(doc, {**debate, "intent": intent})
        assert "净资产收益率" in result and "仓位上限10%" in result and "000002" in result
        assert "未采纳原因" in result
        assert render_reader_report(doc, debate, language="en") == doc
        assert "裁决" not in render_reader_report(doc, {"success": False})
    assert render_reader_report("报告已隔离", debate) == "报告已隔离"


def test_judge_receives_both_theses(debate):
    args = ({}, debate["primary_thesis"], debate["opposing_thesis"])
    context = _compact_judge_context(*args)
    assert context["primary"]["failure_conditions"] == ["跌破前低"]
    assert context["opposing"]["primary_challenges"] == ["支撑未经验证"]
    retry = _build_judge_retry_prompt(*args, "")
    assert "均线仍有支撑" in retry and "放量下跌" in retry


def test_archive_and_readback_preserve_original(tmp_path, monkeypatch):
    from api.v1.endpoints import agent

    monkeypatch.setattr(agent, "_trace_artifact_root", lambda: tmp_path)
    writer = agent.TraceArtifactWriter("trace-reader")
    writer.initialize(request=agent.AgentTraceRunRequest(message="持仓复盘"), context={})
    original = "## 持仓复盘\n\nMA10 回升，持仓成本 8 元。\n\n## 风险\n\n仓位上限为 10%。"
    writer.finalize(result=SimpleNamespace(content=original, success=True))
    assert (writer.path / "report_source.md").read_text() == original
    reader = (writer.path / "final.md").read_text()
    assert "10日均线" in reader
    assert agent._trace_history_item_from_artifact("trace-reader", writer.path)["result"]["content"] == reader


def test_selection_main_keeps_appendix_separate():
    from src.agent.stock_selection import _apply_report_split, APPENDIX_SEPARATOR

    obj = SimpleNamespace(final_markdown="## 首选\n000001 的 ROE 上升。" + APPENDIX_SEPARATOR + "原始证据")
    _apply_report_split(obj)
    assert obj.final_markdown == "## 首选\n000001 的净资产收益率上升。"
    assert obj.appendix_markdown == "原始证据"


def test_evidence_checks_and_scenarios(debate):
    from src.agent.debate import _normalize_judge, _verified_business_case

    bundle = {"evidence_ledger": [{"ref": "r", "status": "success", "dimension": "fundamental"}]}
    payload = {"business_case": {"refs": ["r"], "business": "年报披露主营业务收入"}}
    assert not _verified_business_case(payload, {})
    debate["primary_thesis"]["business_case"] = _verified_business_case(payload, bundle)
    debate["judge_decision"] = _normalize_judge({
        **debate["judge_decision"], "dispute": "经营改善是否持续？",
        "scenarios": {"improve": "下季现金流回升，复查盈利质量", "weaken": "跌至4.12元买入"},
    })
    text = REPORT.replace("EPS 为负", "市盈率为负，单季市盈率 337.8，系统确定性评分仅 2/20"
                          "\n- 有效样本 3，上涨概率 0.375\n未提供可展示的确定性评分")
    report = render_reader_report(text, debate)
    assert "年报披露" in report and "经营改善是否持续" in report and "下季现金流" in report
    assert "数据核对" in report
    for token in ("337.8", "2/20", "0.375", "4.12"):
        assert token not in report


def test_chart_visibility(tmp_path, monkeypatch):
    from fastapi import HTTPException
    from api.v1.endpoints import agent

    run_id = "20261211-153000-trace-private"
    (tmp_path / run_id).mkdir()
    monkeypatch.setattr(agent, "_trace_artifact_root", lambda: tmp_path)
    monkeypatch.setattr(agent, "require_actor", lambda request: {"id": 1})
    with pytest.raises(HTTPException) as error:
        agent.get_agent_trace_chart(run_id)
    assert error.value.status_code == 404


def test_partial_business_case_does_not_impersonate_judge(debate):
    debate.update(enabled=True, success=False, error="llm_json_parse_failed:opposing_thesis", judge_decision={})
    debate["primary_thesis"]["business_case"] = {"business": "主营租赁", "refs": ["ref"]}
    source = ("## 一、Planning 摘要\n|步骤|过程|\n## 二、Execute 证据摘要\n证据保留\n"
              "## 八、反方审查与 Judge 裁决（可审计摘要）\n| Judge 裁决 | 模拟判词 |\n"
              "## 九、风险提醒\n保留风险\n```json\n{\"intent\":\"entry_analysis\"}\n```\n")
    report = render_reader_report(source, debate)
    assert "裁判未运行" in report and "未经完整复核" in report and "主营租赁" in report
    assert "证据保留" in report and "保留风险" in report
    assert "模拟判词" not in report and "intent" not in report and "步骤" not in report
    assert reader_quality({"status": "ok"}, debate, report)["review_status"] == "failed"


def test_validate_rendered_scenarios_against_original_observations(debate):
    debate["enabled"] = True
    debate["primary_thesis"]["business_case"] = {"business": "经营基础", "refs": ["r"]}
    judge = debate["judge_decision"]
    judge["dispute"] = "收盘能否企稳"
    judge["scenarios"] = {"improve": "收复9.91，量能达1.2倍", "range": "在8.44至9.91之间震荡",
                          "weaken": "跌破8.44后复核"}
    source = REPORT.replace("MA10仍有支撑", "MA10为9.91，前低8.44，成交量为均量1.2倍")
    report = render_reader_report(source, debate)
    assert "## 未来如何验证" in report
    assert reader_quality({}, debate, report)["review_status"] == "complete"
    judge["scenarios"].update(range="在8.44买入", weaken="跌破7.02后复核")
    report = render_reader_report(source, debate)
    quality = reader_quality({"status": "ok"}, debate, report)
    assert quality["review_status"] == "partial"
    assert quality["review_missing"] == ["分歧延续", "走势恶化"]
    assert "7.02" not in report and "8.44买入" not in report


def test_selection_research_terms_are_localized():
    text = render_reader_report("# 选股分析报告\n\nget_market_indices、trend_strength、KDJ_J、get_tushare_stk_factor")
    assert "市场指数、趋势强度、随机指标敏感线、技术指标" in text
