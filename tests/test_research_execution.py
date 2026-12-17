"""Exercise the research stage boundary inside the real shared tool loop."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import plan, run_research


def execute(question, responses, base=None):
    adapter = Mock()
    adapter.call_with_tools.side_effect = responses
    executor = SimpleNamespace(max_steps=6, tool_registry=base or ToolRegistry(), llm_adapter=adapter)
    events = []
    result = run_research(executor, question, {"research_plan": plan(question)}, events.append)
    scopes = [{t["function"]["name"] for t in args.args[1]} for args in adapter.call_with_tools.call_args_list]
    return result, scopes, events


def test_independent_records_only_retry_the_missing_dataset():
    q = "000001最近的回购和解禁记录"
    registry = ToolRegistry()
    buyback, unlock = "get_tushare_repurchase", "get_tushare_share_float"
    common = dict(ts_code="000001.SZ", ann_date="20250303")
    for tool, row in [(buyback, dict(common, amount=123)), (unlock, dict(common, float_date="20250401", float_share=432))]:
        registry.register(ToolDefinition(tool, "测试", [], lambda row=row: {"items": [row]}))
    result, scopes, _ = execute(q, [
        LLMResponse(tool_calls=[ToolCall("1", buyback, {})]),
        LLMResponse(tool_calls=[ToolCall("2", unlock, {})]),
        LLMResponse(content="000001 回购和解禁记录的公告日均为2025年3月3日。"),
        LLMResponse(content='{"missing":[]}'),
    ], registry)
    assert scopes == [{buyback, unlock}, {unlock}, set(), set()]
    assert result.success and result.report_quality["status"] == "ok"
    audit = result.report_quality["evidence_audit"]
    assert len(audit["steps"]) == 2 and not audit["gaps"]
    assert [s["stage"] for s in audit["stages"]] == plan(q)["execution_plan"]


@pytest.mark.parametrize("missed", [False, True])
def test_ranking_stages_follow_observed_issuers_and_dates(monkeypatch, missed):
    q = "样本IPO概念关联股票前1"
    reg = ToolRegistry()
    url = "https://static.cninfo.com.cn/finalpage/2025-02-11/1222502508.PDF"
    reg.register(ToolDefinition("get_tushare_announcements", "公告", [], lambda **kw: dict(
        status="ok", items=[dict(title="测试投资进展公告", ts_code="000001.SZ", ann_date="20250211", url=url)])))

    def fetch(api, **kwargs):
        stamp = {"trade_date": kwargs["trade_date"]} if "trade_date" in kwargs else {}
        if api.endswith("_index"):
            return [dict(name="样本概念", ts_code="X", **stamp)]
        return [dict(ts_code="X", con_code=code, name=name, con_name=name, **stamp)
                for code, name in [("000000.SZ", "乙公司"), ("000001.SZ", "甲公司")]]

    monkeypatch.setattr("src.agent.research_themes._fetch", fetch)
    monkeypatch.setattr("src.agent.research_disclosures._pages", lambda _: ["证券代码：000001。甲公司与样本签订合同。"])
    monkeypatch.setattr("src.agent.trace_research._news", lambda **kw: {"items": [
        dict(date="2025-02-12", title="样本IPO报道", snippet="甲公司发布公告", url="https://example.org/a")]})
    responses = [
        LLMResponse(tool_calls=[ToolCall("a", "research_news", {"query": "样本IPO"}),
                                ToolCall("b", "research_theme_members", {"theme": "样本", "limit": 1})]),
        LLMResponse(tool_calls=[ToolCall("c", "get_tushare_announcements", {"stock_code": "000001"})]),
        LLMResponse(tool_calls=[ToolCall("d", "research_disclosure",
                                         dict(stock_code="000001", ann_date="2025-02-11", keyword="样本"))]),
        LLMResponse(content="1. 000001 甲公司与样本签订合同，不足以确认上市收益。"),
        LLMResponse(content='{"missing":[]}'),
    ]
    if missed:
        responses[2:3] = [LLMResponse(tool_calls=[ToolCall(key, "research_news", {"query": "越级"})])
                          for key in ("x", "y")]
    result, scopes, events = execute(q, responses, reg)
    assert result.report_quality["status"] == "ok" and result.report_quality["reviewed"]
    assert result.total_steps == len(scopes) == 5 + int(missed)
    assert scopes[0] == {"research_news", "research_theme_members"}
    assert "get_tushare_announcements" in scopes[1] and "research_disclosure" not in scopes[1]
    assert "research_disclosure" in scopes[2] and "research_news" not in scopes[2]
    assert scopes[-2:] == [set(), set()]
    stages = result.report_quality["evidence_audit"]["stages"]
    assert "000001" in str(stages[1]["observations"]) and "20250211" in str(stages[2]["observations"])
    assert list(dict.fromkeys(s["stage"] for s in stages)) == plan(q)["execution_plan"]
    assert "核查关系与反证" in [e.get("message") for e in events]


def test_no_early_answer_or_cross_stage_tool_call(monkeypatch):
    q = "今天哪些行业领涨，原因是什么？"
    today = plan(q)["as_of"]
    reg = ToolRegistry()
    reg.register(ToolDefinition("get_sector_rankings", "行业", [], lambda: {
        "ranking_basis": "按涨跌幅排序",
        "top_sectors": [{"trade_date": today, "name": "甲行业", "change_pct": 1.2}]}))
    search = Mock(return_value={"items": [{"url": "https://example.org", "title": "甲行业"}]})
    monkeypatch.setattr("src.agent.trace_research._news", search)
    result, scopes, _ = execute(q, [
        LLMResponse(content="提前编造结论"),
        LLMResponse(tool_calls=[ToolCall("a", "research_news", {"query": "越过行情"})]),
        LLMResponse(tool_calls=[ToolCall("b", "get_sector_rankings", {}),
                                ToolCall("bb", "research_news", {"query": "违规混入"})]),
        LLMResponse(tool_calls=[ToolCall("c", "research_news", {"query": "甲行业"})]),
        LLMResponse(content="仅有报道，无法证明因果。"),
        LLMResponse(content='{"missing":[]}'),
    ], reg)
    search.assert_called_once_with(query="甲行业")
    assert scopes[:3] == [{"get_sector_rankings"}] * 3
    assert "get_sector_rankings" not in scopes[3] and "提前编造" not in result.content
    assert result.total_steps == 6 and result.report_quality["reviewed"]


def test_missing_industry_stops_before_cause():
    reg = ToolRegistry()
    reg.register(ToolDefinition("get_sector_rankings", "行业", [], lambda: {"status": "empty", "top_sectors": []}))
    result, scopes, _ = execute("今天哪些行业领涨，原因是什么？", [
        LLMResponse(tool_calls=[ToolCall("a", "get_sector_rankings", {})]),
        LLMResponse(content="没有取得榜单。"), LLMResponse(content='{"missing":[]}'),
    ], reg)
    assert scopes == [{"get_sector_rankings"}, set(), set()]
    assert result.report_quality["status"] == "incomplete" and "未取得" in result.content


def test_specialists_and_simple_questions_keep_short_path():
    for q in ["什么是市盈率", "600519最近20个交易日累计涨幅", "我的持仓是否有合作风险"]:
        assert plan(q)["execution_plan"] == []


def test_segment_stage_waits_for_both_issuers_in_same_period(monkeypatch):
    q = "对比600519和000858的盈利能力与主营构成"
    reg = ToolRegistry()
    reg.register(ToolDefinition("get_tushare_financial_indicators", "财务", [], lambda stock_code: dict(
        items=[dict(ts_code=stock_code, end_date="20250630", roe_waa=12, grossprofit_margin=40)])))
    monkeypatch.setattr("src.agent.research_company.segments", lambda code, period, *args: dict(
        stock_code=code, period=period, dimension="产品", items=[dict(name="样本", amount=1)], status="ok"))
    result, scopes, _ = execute(q, [
        LLMResponse(tool_calls=[ToolCall(code, "get_tushare_financial_indicators", dict(stock_code=code))
                                for code in ["600519", "000858"]]),
        LLMResponse(tool_calls=[ToolCall("a", "research_segments", dict(stock_code="600519", period="2025-06-30")),
                                ToolCall("b", "research_segments", dict(stock_code="000858", period="2024-12-31"))]),
        LLMResponse(tool_calls=[ToolCall("c", "research_segments", dict(stock_code="000858", period="2025-06-30"))]),
        LLMResponse(content="600519 和 000858 的同期毛利率均为40%，主营均为样本。"),
        LLMResponse(content='{"missing":[]}'),
    ], reg)
    assert scopes[1:3] == [{"research_segments"}] * 2
    stages = result.report_quality["evidence_audit"]["stages"]
    assert stages[2]["observations"] == ["共同报告期 2025-06-30", "待核对 000858"]
    assert scopes[-2:] == [set(), set()]


def test_unmatched_members_trigger_targeted_search_before_issuer_checks(monkeypatch):
    q = "DeepSeek IPO概念关联股票，按优先级列出前10"
    monkeypatch.setattr("src.agent.trace_research._news", lambda **kw: dict(items=[
        dict(title="DeepSeek IPO传闻", date="2025-02-11", url="https://example.org/a")]))
    monkeypatch.setattr("src.agent.research_themes.theme_members", lambda *a, **kw: dict(
        items=[dict(code="000001.SZ", name="甲公司")], status="partial", total_rows=770))
    result, scopes, _ = execute(q, [
        LLMResponse(tool_calls=[ToolCall("a", "research_news", {"query": "DeepSeek IPO"}),
                                ToolCall("b", "research_theme_members", {"theme": "DeepSeek"})]),
        LLMResponse(tool_calls=[ToolCall("c", "research_news", {"query": "DeepSeek 参股 澄清"})]),
        LLMResponse(content="没有可靠公司。"), LLMResponse(content="没有可靠公司。"),
        LLMResponse(content="没有依据。"), LLMResponse(content='{"missing":[]}'),
    ])
    assert scopes[1] == {"research_news"} and "research_news" not in scopes[2]
    assert result.report_quality["status"] == "incomplete"
    assert "1. 000001" not in result.content


def test_media_footer_is_not_an_issuer():
    from src.agent.research_execution import _observations
    calls = [dict(tool="research_theme_members", result_json=dict(items=[
        dict(code="300059.SZ", name="东方财富"), dict(code="000818.SZ", name="航锦科技")])),
        dict(tool="research_news", result_json=dict(items=[dict(title="航锦科技发布公告_东方财富网股吧")]))]
    assert _observations(calls)[0] == ["000818"]


def test_review_can_see_late_rows_and_counts():
    from src.agent.trace_research import _review_material
    rows = [dict(name=str(i), change_pct=i) for i in range(5)]
    for tool, data, token in [
        ("get_sector_rankings", dict(top_sectors=rows), "change_pct"),
        ("research_theme_members", dict(total_rows=770), "770"),
        ("get_cls_telegraph_news", dict(results=[dict(title="甲"), dict(title="乙")]), "乙"),
    ]:
        material = _review_material(dict(tool=tool, result_preview="截断", result_json=data))
        assert token in str(material)
    assert _review_material(dict(tool="get_sector_rankings", result_json=dict(top_sectors=rows)))[
        "top_sectors"][4]["change_pct"] == 4


def test_sector_context_needs_matching_leader_and_earlier_timestamp():
    from src.agent.trace_research import _sector_context
    day = "2026-12-15"
    sector = dict(name="设备", leading_stock="样本公司", trade_date=day, quote_time=day + "T10:00:00+08:00")
    calls = [dict(tool="get_sector_rankings", success=True, result_json=dict(
        ranking_basis="涨跌幅排序", top_sectors=[sector])),
        dict(tool="get_cls_telegraph_news", success=True, result_json=dict(status="ok", results=[
            dict(title=title, published_at=day + hour, url="https://www.cls.cn/detail/1")
            for title, hour in [("样本公司开盘", "T09:35:00+08:00"), ("样本公司午间", "T12:00:00+08:00"),
                                ("其他公司", "T09:55:00+08:00")]]))]
    note = _sector_context(calls, day, 5)
    assert "开盘" in note and "午间" not in note and "其他公司" not in note


def test_investment_leads_never_treat_headlines_as_primary():
    from src.agent.trace_research import _investment_leads
    calls = [dict(tool="research_news", success=True, result_json=dict(items=[
        dict(title=title, date="2026-01-01", url="https://example.org/a")
        for title in ["样本间接投资深度求索", "样本间接投资深度求索", "辟谣参股DeepSeek", "无关公司入股"]]))]
    assert len(_investment_leads("DeepSeek", calls, "2026-12-15")) == 1
    assert not _investment_leads("DeepSeek", calls, "2025-12-15")
