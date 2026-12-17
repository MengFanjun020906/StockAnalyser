"""Coverage and abstention tests using synthetic, non-investment examples."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.research_evidence import assess
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import plan, run_research


def source(code, text, provider="research_disclosure", day="2025-01-01", url=None):
    field = {"research_disclosure": "excerpt", "research_news": "snippet", "research_company_reply": "reply"}[provider]
    row = dict(stock_code=code, date=day, url=url or f"https://example.org/{provider}/{code}")
    row[field] = text
    return dict(tool=provider, success=True, result_json={"items": [row]})


def test_rank_needs_primary_evidence_per_issuer():
    q = "样本关联股票前2"
    draft = "1. 000001 甲\n2. 000002 乙"
    calls = [source("000001", "已签约"), source("000002", "000002 签约", "research_news")]
    result = assess(plan(q), q, draft, calls)
    assert result["steps"][0]["missing_codes"] == ["000002"]
    calls.append(source("000002", "已签约", "research_company_reply"))
    assert not assess(plan(q), q, draft, calls)["gaps"]
    assert assess(plan(q), q, draft.replace("000002", "000001"), calls)["gaps"]


def test_company_date_and_sources_are_distinct():
    q = "核实000001是否合作"
    spec = plan(q)
    assert assess(spec, q, "", [source("000002", "有合作")])["gaps"]
    assert assess(spec, q, "", [source("000001", "有合作", day="2099-01-01")])["gaps"]
    a = source("000001", "未开展业务合作")
    b = source("000001", "已经开展业务合作", "research_company_reply")
    assert assess(spec, q, "", [a, b])["disagreements"]
    assert not assess(spec, q, "", [a, source("000002", "已经开展业务合作")])["disagreements"]
    assert not assess(spec, q, "", [a, source("000001", "是否开展业务合作？")])["disagreements"]
    assert not assess(spec, q, "", [a, source("000001", "开展合作")])["disagreements"]


@pytest.mark.parametrize("question", ["什么是市盈率", "我的持仓是否有合作风险", "美股关联公司前3"])
def test_special_scope(question):
    assert not plan(question)["evidence_plan"]


def test_window_is_not_interchangeable():
    q = "600519近20个交易日累计涨幅"
    payload = dict(tool="research_returns", result_json=dict(code="600519", periods=10))
    assert assess(plan(q), q, "", [payload])["gaps"]
    payload["result_json"]["periods"] = 20
    assert assess(plan(q), q, "", [payload])["gaps"]
    from src.agent.research_prices import close_stats
    payload["result_json"].update(close_stats([dict(date=f"2025-01-{day:02}", close=day) for day in range(1, 22)]))
    assert not assess(plan(q), q, "", [payload])["gaps"]


def test_common_period_required():
    q = "对比600519和000858的盈利能力"
    assert assess(plan(q), q, "", [])["gaps"]
    assert not assess(plan(q), q, "", [], common_period=True)["gaps"]


def test_repair_uses_preserved_calls_and_targets_only_missing_code(monkeypatch):
    q = "核实000001与000002是否开展合作"
    seen = []

    def lookup(stock_code, keyword=""):
        seen.append(stock_code)
        return source(stock_code, "已开展合作", "research_company_reply")["result_json"]

    monkeypatch.setattr("src.agent.research_company.company_reply", lambda code, day, keyword: lookup(code))
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("a", "research_company_reply", {"stock_code": "000001"})]),
        LLMResponse(content="已经全部确认"),
        LLMResponse(content='{"missing":[]}'),
        LLMResponse(tool_calls=[ToolCall("b", "research_company_reply", {"stock_code": "000002"})]),
        LLMResponse(content="已分别核对两家公司的回复。"),
        LLMResponse(content='{"missing":[]}'),
    ]
    registry = ToolRegistry()
    registry.register(ToolDefinition("get_market_indices", "指数", [], lambda: {}))
    executor = SimpleNamespace(tool_registry=registry, llm_adapter=adapter, max_steps=6)
    phases = []
    result = run_research(executor, q, {"research_plan": plan(q)}, phases.append)
    assert seen == ["000001", "000002"]
    assert result.report_quality["status"] == "ok"
    assert result.report_quality["evidence_audit"]["stop_reason"] == "取证与复核完成"
    assert result.total_steps == 6
    assert any("000002" in str(p.get("checks")) and "000001" not in str(p.get("checks")) for p in phases)


def test_ipo_question_needs_dated_event_and_primary_evidence_for_topic():
    q = "DeepSeek IPO概念关联股票，按优先级列出前1"
    spec = plan(q)
    assert [step["key"] for step in spec["evidence_plan"]] == ["event", "members", "ranking"]
    calls = [dict(tool="research_theme_members", arguments=dict(theme="DeepSeek")),
             source("000001", "其他公司上市", "research_news"), source("000001", "另一项目合作")]
    draft = "1. 000001 公司甲"
    report = assess(spec, q, draft, calls)
    assert len(report["gaps"]) == 2
    calls.append(source("000001", "DeepSeek 上市传闻尚未获证实", "research_news"))
    calls.append(source("000001", "仅适配DeepSeek模型", url="https://example.org/announcement"))
    assert assess(spec, q, draft, calls)["gaps"]
    calls.append(source("000001", "通过基金间接投资深度求索公司", url="https://example.org/confirmed"))
    assert not assess(spec, q, draft, calls)["gaps"]
    assert assess(spec, q, draft + "和000002", calls)["gaps"]


def test_segment_comparison_cannot_mix_periods_or_dimensions():
    q = "对比000001和000002在2025年分地区收入"
    spec = plan(q)
    calls = [dict(tool="research_segments", result_json=dict(stock_code=code, dimension="地区", period=day))
             for code, day in [("000001", "2025-06-30"), ("000002", "2025-12-31")]]
    assert assess(spec, q, "", calls)["gaps"]
    calls[1]["result_json"]["period"] = "2025-06-30"
    assert not assess(spec, q, "", calls)["gaps"]
    calls[1]["result_json"]["dimension"] = "产品"
    assert assess(spec, q, "", calls)["gaps"]
