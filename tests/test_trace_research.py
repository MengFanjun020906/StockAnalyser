import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api.v1.endpoints import agent
from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import _returns, plan, run_research


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "_classify_trace_report_intent_with_mimo", lambda _: (None, {}))
    monkeypatch.setattr(agent, "_trace_artifact_root", lambda: tmp_path)
    monkeypatch.setattr(agent, "_ingest_trace_to_graphiti", Mock())
    monkeypatch.setattr(agent, "get_config", lambda: SimpleNamespace(
        is_agent_available=lambda: True, report_language="zh", database_path=str(tmp_path / "test.db")))
    monkeypatch.setattr(agent.user_service, "record_audit", Mock())


@pytest.mark.parametrize("message", [
    "Deepseek IPO概念关联股票，按优先级列出前10", "最近市场主线有哪些变化？",
    "解释一下什么是均线多头排列", "如果人民币持续升值，对航空和出口制造有什么影响？",
    "比较 600519 和 000858 的盈利能力", "对比 AAPL 和 MSFT",
    "今天光模块板块为什么跌？", "市场风格最近有哪些变化？", "最近北向资金主要流向哪些行业？",
    "商业航天产业链中谁有真实订单？", "复盘本周市场", "市盈率为负意味着什么？",
    "历史上春节后五个交易日上涨概率如何？", "统计600519最近20个交易日的累计涨幅",
    "行业市盈率应该怎么算？", "降息如何影响债券价格？", "核验这条新闻的真实性",
    "解释一下什么是股息率", "哪些行业受益于油价下降？", "最新半导体政策影响哪些产业？",
    "过去十年沪深300每年最大回撤是多少？", "分析港股市场近期资金流向", "为什么业绩增长股价却下跌？",
    "上次提到的风险有变化吗？", "帮我看看科技板块的估值分布", "黄金和黄金股有什么区别？",
    "如何理解现金流量表？", "两家公司在商业模式上有什么差异？", "人工智能产业链有什么新消息？",
    "本轮经济周期的主要风险是什么？",
])
def test_question_routing(message):
    ctx = agent._build_trace_context(request=agent.AgentTraceRunRequest(
        message=message, inject_portfolio_context=False), config=agent.get_config())
    assert ctx["research_plan"]["research"]
    assert agent._prefetch_trace_composite_verdict(ctx) is None
    assert ctx["agent_user_context"].report.intent == "qa"


@pytest.mark.parametrize("message,explicit", [
    ("分析贵州茅台600519现在能否入场", None), ("明天可以买什么股票", None),
    ("帮我选股，推荐三只", None), ("我持有 600519，该减仓吗", None),
    ("对比两家公司", "watchlist_scan"), ("研究600519", "entry_analysis"),
    ("请看持仓", "position_review"), ("分析本次公告", "event_impact"),
])
def test_existing_specialists_stay_in_place(message, explicit):
    ctx = agent._build_trace_context(request=agent.AgentTraceRunRequest(
        message=message, report_intent=explicit, inject_portfolio_context=False), config=agent.get_config())
    assert not ctx.get("research_plan")


def executor_with(*responses):
    registry = ToolRegistry()
    registry.register(ToolDefinition("get_market_indices", "查询指数", [], lambda: {"close": 123}))
    registry.register(ToolDefinition("get_portfolio_snapshot", "private", [], lambda: pytest.fail("private")))
    model = Mock()
    model.call_with_tools.side_effect = responses
    return SimpleNamespace(max_steps=6, tool_registry=registry, llm_adapter=model)


@pytest.mark.parametrize("stream", [True, False])
def test_research_endpoints_repair_then_read_exact_run(stream, monkeypatch):
    content = "根据本次指数行情，收盘点位为123。"
    executor = executor_with(
        LLMResponse(content="未查证"),
        LLMResponse(content='{"missing":["缺少行情"]}'),
        LLMResponse(tool_calls=[ToolCall("1", "get_market_indices", {})]),
        LLMResponse(content=content), LLMResponse(content='{"missing":[]}'),
    )
    monkeypatch.setattr(agent, "_build_executor", lambda *_: executor)
    monkeypatch.setattr(agent, "_build_trace_composite_verdict_payload", lambda **kw: pytest.fail("score"))
    monkeypatch.setattr(agent, "_build_trace_risk_gate_payload", lambda **kw: pytest.fail("risk"))
    monkeypatch.setattr("src.services.signal_lifecycle_service.SignalLifecycleService",
                        lambda: pytest.fail("signal"))
    request = agent.AgentTraceRunRequest(message="今天指数收盘点位是多少？", inject_portfolio_context=False)

    async def run():
        if stream:
            response = await agent.stream_agent_trace(request)
            chunks = [s.decode() if isinstance(s, bytes) else s async for s in response.body_iterator]
            events = [json.loads(s[6:]) for s in "".join(chunks).splitlines() if s.startswith("data: ")]
            assert any(e["type"] == "research_phase" for e in events)
            assert events[-1]["type"] == "done"
            return events[-1]
        return (await agent.run_agent_trace(request)).model_dump()

    answer = asyncio.run(run())
    assert answer["success"] and answer["content"] == content
    assert answer["report_quality"]["repair_attempted"]
    assert answer["report_quality"]["reviewed"]
    assert "get_market_indices" in answer["report_quality"]["available_tools"]
    assert answer["report_quality"]["evidence"][0]["status"] == "ok"
    assert not answer["risk_gate"] and not answer["composite_verdict"]
    overview = asyncio.run(agent.get_agent_trace_session(answer["session_id"], overview=True))["result"]
    full = asyncio.run(agent.get_agent_trace_run(overview["details_run_id"]))["result"]
    assert overview["content"] == full["content"] == content
    assert full["planner"]["research"] and full["tool_calls"][0]["tool"] == "get_market_indices"
    assert "get_portfolio_snapshot" not in str(executor.llm_adapter.call_with_tools.call_args_list[0].args[1])


def test_quick_answers_reject_tool_text():
    executor = executor_with(*[LLMResponse(content="<![CDATA[research_news()]]>") for _ in range(2)])
    q = "什么是市盈率？"
    answer = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert not answer.success and "CDATA" not in answer.content
    assert executor.llm_adapter.call_with_tools.call_args.args[1] == []


def test_returns_require_complete_series():
    registry = ToolRegistry()
    bars = [{"date": f"2026-01-0{i}", "close": price} for i, price in [(3, 11), (1, 10), (2, 12)]]
    registry.register(ToolDefinition("get_daily_history", "行情", [], lambda **kw: {"data": bars}))
    result = _returns(registry, "600519", 2)
    assert result["up_days"] == 1 and result["up_pct"] == 50 and result["return_pct"] == 10
    assert "error" in _returns(registry, "600519", 3)


def test_cross_check_uses_common_period_and_ignores_unknown_links():
    from src.agent.trace_research import _profitability_table, _remove_unverified_urls
    calls = [{"tool": "get_tushare_financial_indicators", "success": True, "result_json": {"items": rows}}
             for rows in [[{"ts_code": "600519.SH", "end_date": "20260930", "roe": 21},
                           {"ts_code": "600519.SH", "end_date": "20260630", "roe": 12}],
                          [{"ts_code": "000858.SZ", "end_date": "20260630", "roe": 9}]]]
    table = _profitability_table("对比600519和000858的盈利能力", calls)
    assert "12.00%" in table and "9.00%" in table and "21.00%" not in table
    calls[0]["result_json"]["items"][1]["roe_waa"] = 11.5
    calls[1]["result_json"]["items"][0]["roe_waa"] = 8.5
    weighted = _profitability_table("对比600519和000858的盈利能力", calls)
    assert "加权平均净资产收益率" in weighted and "11.50%" in weighted and "8.50%" in weighted
    difference = _profitability_table("对比600519和000858的盈利能力，差多少个百分点？", calls)
    assert "600519 − 000858（百分点） | 缺失 | 缺失 | +3.00" in difference
    calls.append({"success": True, "result_json": {"items": [{"url": "https://example.com/source"}]}})
    answer = _remove_unverified_urls("https://example.com/source https://example.com/invented", calls)
    assert answer == "https://example.com/source 链接未核实"


def test_stale_popularity_cannot_be_used_as_today_return_ranking():
    from src.agent.trace_research import _check
    spec = plan("今天哪些板块领涨？")
    calls = [{"success": True, "tool": "get_sector_rankings", "result_preview": "有数据",
              "result_json": {"top_sectors": [{"trade_date": spec["as_of"], "ranking_basis": "热榜"}]}}]
    assert "未核实当日" in _check("领涨板块", calls, spec, [])[0]
    calls[0]["result_json"]["top_sectors"][0]["ranking_basis"] = "涨幅"
    assert not _check("领涨板块", calls, spec, [])


def test_rank_coverage_does_not_count_repeated_headings_or_allow_wrong_topic():
    from src.agent.trace_research import _check
    spec = plan("列出关联公司前10")
    calls = [{"success": True, "tool": "get_market_indices", "result_preview": "有数据"}]
    gaps = _check("1. 甲\n2. 乙\n" * 5, calls, spec, [])
    assert len(gaps) == 2
    assert not plan("十年前10月的行情")["requested_count"]


def test_uncorroborated_answer_cannot_create_trade_pick():
    q = "新政策主要利好哪些行业"
    executor = executor_with(
        LLMResponse(content="执行首选：甲"), LLMResponse(content='{"missing":[]}'),
        LLMResponse(content="执行首选：甲"), LLMResponse(content='{"missing":[]}'),
    )
    answer = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert not answer.success and "执行首选" not in answer.content
    assert answer.report_quality["status"] == "incomplete"


def test_session_memory_obeys_ownership(tmp_path):
    path = tmp_path / "20261214-100000-trace-test"
    path.mkdir()
    (path / "owner.json").write_text('{"user_id":3}')
    (path / "session_memory.json").write_text('{"question":"private"}')
    assert not agent._load_trace_session_memory("trace-test", actor={"id": 5})
    assert agent._load_trace_session_memory("trace-test", actor={"id": 3})["question"] == "private"


@pytest.mark.parametrize("days", [0, 241, -5, 1.5, True])
def test_never_substitute_a_different_return_window(days):
    assert "error" in _returns(ToolRegistry(), "600519", days)


def test_research_uses_sixth_step_for_final_review_and_keeps_evidence():
    request = "今日哪些行业领涨？"
    responses = [
        LLMResponse(tool_calls=[ToolCall("a", "get_market_indices", {})]),
        LLMResponse(tool_calls=[ToolCall("b", "get_sector_rankings", {})]),
        LLMResponse(content="一份没有时点的榜单"),
        LLMResponse(tool_calls=[ToolCall("c", "get_sector_rankings", {})]),
        LLMResponse(content="已确认今日行业榜单。"),
        LLMResponse(content='{"missing":[]}'),
    ]
    executor = executor_with(*responses)
    spec = plan(request)
    fetch = Mock(side_effect=[{"top_sectors": [{"name": "甲", "trade_date": "20200101"}]},
                              {"top_sectors": [{"name": "乙", "trade_date": spec["as_of"]}]}])
    executor.tool_registry.register(ToolDefinition("get_sector_rankings", "板块涨跌", [], fetch))
    result = run_research(executor, request, {"research_plan": spec}, None)
    assert result.total_steps == 6 and result.success
    assert result.report_quality["reviewed"] and result.report_quality["repair_attempted"]
    assert result.report_quality["status"] == "ok"


def test_bad_link_does_not_remove_verified_facts():
    q = "最近发生什么？"
    executor = executor_with(
        LLMResponse(tool_calls=[ToolCall("m", "get_market_indices", {})]),
        LLMResponse(content="收盘点位123，[出处](https://example.org/made-up)"),
        LLMResponse(content='{"missing":[]}'),
    )
    executor.max_steps = 3
    result = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert "123" in result.content and "https://" not in result.content
    assert result.report_quality["status"] == "incomplete"


def test_empty_tool_result_does_not_count_as_evidence():
    from src.agent.trace_research import _check
    for payload in ({"status": "not_supported"}, {"items": []}, {"data": None}):
        calls = [{"tool": "get_sector_rankings", "success": True, "result_preview": json.dumps(payload)}]
        assert "没有取得可核对的数据" in _check("这是答案", calls, plan("最近行情如何"), [])


def test_industry_ranker_uses_return_not_flow_and_does_not_change_shared_tools(monkeypatch):
    from src.agent.trace_research import _registry
    spec = plan("今天A股哪些板块领涨？")
    registry = ToolRegistry()
    registry.register(ToolDefinition("get_sector_rankings", "人气", [], lambda: {"popularity": True}))
    rows = [{"name": "旧数据", "trade_date": "20010101", "pct_change": 12},
            {"name": "甲", "trade_date": spec["as_of"], "pct_change": 1, "net_inflow": 900},
            {"name": "乙", "trade_date": spec["as_of"], "pct_change": 2, "net_inflow": 10}]
    registry.register(ToolDefinition("get_tushare_moneyflow_ind_dc", "行业资金", [],
                                     lambda **kw: {"status": "ok", "items": rows}))
    registry.register(ToolDefinition("get_market_capital_flow", "资金", [], lambda: {}))
    research = _registry(registry, spec)
    assert "get_market_capital_flow" not in research
    assert "get_market_capital_flow" in _registry(registry, plan("今天哪些行业领涨，资金流入多少？"))
    ranked = research.execute("get_sector_rankings")
    assert [row["name"] for row in ranked["top_sectors"]] == ["乙", "甲"]
    assert registry.execute("get_sector_rankings") == {"popularity": True}
    rows.clear()
    monkeypatch.setattr("src.agent.tools.market_tools._get_eastmoney_industry_rankings_fast",
                        lambda *a, **kw: ([], [], [], ""))
    assert research.execute("get_sector_rankings")["status"] == "unavailable"


def test_secondary_industry_source_requires_matching_quote_timestamp(monkeypatch):
    from src.agent.tools import market_tools
    from src.agent.trace_research import _dated_industry_returns
    from datetime import datetime

    def quote(name, stamp, pct):
        return {"f14": name, "f124": int(datetime.fromisoformat(stamp + "+08:00").timestamp()), "f3": pct}

    rows = [quote("上周", "2026-12-11T15:00", 20), quote("盘前", "2026-12-14T08:45", 18),
            quote("行业甲", "2026-12-14T10:00", 2), quote("行业乙", "2026-12-14T09:59", -1),
            {"f14": "缺少日期", "f3": 10}]
    response = Mock()
    response.json.return_value = {"data": {"diff": rows}}
    fetch = Mock(return_value=response)
    monkeypatch.setattr(market_tools.requests, "get", fetch)
    data = _dated_industry_returns(ToolRegistry(), "2026-12-14")
    assert [row["name"] for row in data["top_sectors"]] == ["行业甲", "行业乙"]
    assert data["bottom_sectors"][0]["name"] == "行业乙"
    assert "f124" in fetch.call_args.kwargs["params"]["fields"]
    market_tools._get_eastmoney_industry_rankings_fast(5)
    assert "f124" not in fetch.call_args.kwargs["params"]["fields"]


def test_no_news_keeps_dated_performance_but_withholds_unsupported_cause():
    q = "今天哪些行业领涨？解释原因"
    spec = plan(q)
    executor = executor_with(
        LLMResponse(tool_calls=[ToolCall("m", "get_sector_rankings", {})]),
        LLMResponse(content="编造的涨幅原因"), LLMResponse(content='{"missing":[]}'),
    )
    executor.max_steps = 3
    data = {"status": "ok", "ranking_basis": "按返回的2个行业涨跌幅排序",
            "top_sectors": [{"trade_date": spec["as_of"], "name": "行业甲", "change_pct": 2.5}]}
    executor.tool_registry.register(ToolDefinition("get_sector_rankings", "板块涨跌", [], lambda: data))
    result = run_research(executor, q, {"research_plan": spec}, None)
    assert result.report_quality["status"] == "incomplete" and result.success
    assert "编造" not in result.content and "行业甲" in result.content and "+2.50%" in result.content


@pytest.mark.parametrize("missing", [True, False])
def test_theme_page_and_sources_survive_trace_readback(monkeypatch, missing):
    def fetch(api, **params):
        if missing and api == "ths_index":
            return []
        stamp = {"trade_date": params["trade_date"]} if "trade_date" in params else {}
        if api.endswith("_index"):
            return [dict(ts_code="A", name="样本概念", **stamp)]
        return [dict(ts_code="A", con_code="600001.SH", name="甲", con_name="甲", **stamp)]

    monkeypatch.setattr("src.agent.research_themes._fetch", fetch)
    executor = executor_with(
        LLMResponse(tool_calls=[ToolCall("1", "research_theme_members", {"theme": "样本"}),
                                ToolCall("2", "get_market_indices", {})]),
        LLMResponse(content="本轮查到甲，仅作概念名单参考。"),
        LLMResponse(content='{"missing":[]}'),
    )
    monkeypatch.setattr(agent, "_build_executor", lambda *_: executor)
    req = agent.AgentTraceRunRequest(message="样本概念成分股有哪些？", report_intent="qa", inject_portfolio_context=False)
    answer = asyncio.run(agent.run_agent_trace(req)).model_dump()
    assert answer["success"]
    overview = asyncio.run(agent.get_agent_trace_session(answer["session_id"], overview=True))["result"]
    full = asyncio.run(agent.get_agent_trace_run(overview["details_run_id"]))["result"]
    call = next(c for c in full["tool_calls"] if c["tool"] == "research_theme_members")
    assert call["result_json"]["overlap"] == (None if missing else 1)
    assert answer["report_quality"]["status"] == ("incomplete" if missing else "ok")
    assert ("仅覆盖本轮取得的样本" in answer["content"]) == missing
    assert "tushare:dc_member" in call["research_evidence"]["sources"]
    assert full["content"] == answer["content"]


@pytest.mark.parametrize("reviewed", [False, True])
def test_disclosure_trace_preserves_denial_and_page_links(monkeypatch, reviewed):
    day = "2025-02-11"
    url = "https://static.cninfo.com.cn/finalpage/2025-02-11/1222502508.PDF"
    args = dict(stock_code="688158", ann_date=day, keyword="样本")
    monkeypatch.setattr("src.agent.research_disclosures._pages",
                        lambda _: ["证券代码：688158。未直接或间接持有", "样本公司的股权。"])
    executor = executor_with(
        LLMResponse(tool_calls=[ToolCall("a", "research_disclosure", args)]),
        LLMResponse(content="公司未持股。" if reviewed else "公司确定持股。"),
        LLMResponse(content='{"missing":[]}' if reviewed else '{"missing":["与公告相反"]}'),
    )
    executor.max_steps = 3
    executor.tool_registry.register(ToolDefinition(
        "get_tushare_announcements", "公告", [],
        lambda **kw: dict(status="ok", items=[dict(ann_date=day, ts_code="688158", title="测试公告", url=url)])))
    monkeypatch.setattr(agent, "_build_executor", lambda *_: executor)
    req = agent.AgentTraceRunRequest(message="核对公告原文，是否存在参股关系？",
                                     report_intent="qa", inject_portfolio_context=False)
    result = asyncio.run(agent.run_agent_trace(req)).model_dump()
    assert result["success"]
    assert "公司确定持股" not in result["content"]
    assert "未直接或间接持有样本公司的股权" in result["content"]
    assert url + "#page=1" in result["content"] and "第1–2页" in result["content"]
    assert result["report_quality"]["status"] == ("ok" if reviewed else "incomplete")
    overview = asyncio.run(agent.get_agent_trace_session(result["session_id"], overview=True))["result"]
    full = asyncio.run(agent.get_agent_trace_run(overview["details_run_id"]))["result"]
    assert full["content"] == result["content"] == overview["content"]
    assert full["tool_calls"][0]["result_json"]["items"][0]["check_negation"]


def test_cross_source_conflict_stops_before_vote_and_survives_readback(monkeypatch):
    link = "https://static.cninfo.com.cn/finalpage/2025-02-11/1222502508.PDF"
    monkeypatch.setattr("src.agent.research_disclosures._pages",
                        lambda _: ["证券代码：000001。公司未与示例公司开展业务合作。"])
    monkeypatch.setattr("src.agent.research_company.company_reply", lambda *args: dict(status="ok", items=[
        dict(stock_code="000001", date="2025-02-12", reply="公司已与示例公司开展业务合作。",
             url="https://example.org/reply", title="示例回复")]))
    executor = executor_with(
        LLMResponse(tool_calls=[
            ToolCall("a", "research_disclosure", dict(stock_code="000001", ann_date="2025-02-11", keyword="示例")),
            ToolCall("b", "research_company_reply", dict(stock_code="000001", keyword="示例"))]),
        LLMResponse(content="未经核实的肯定结论"),
    )
    executor.tool_registry.register(ToolDefinition(
        "get_tushare_announcements", "公告", [],
        lambda **kw: dict(status="ok", items=[dict(ann_date="20250211", ts_code="000001", title="测试", url=link)])))
    monkeypatch.setattr(agent, "_build_executor", lambda *_: executor)
    req = agent.AgentTraceRunRequest(message="核实000001与示例公司是否开展合作",
                                     report_intent="qa", inject_portfolio_context=False)
    answer = asyncio.run(agent.run_agent_trace(req)).model_dump()
    assert answer["success"] and answer["report_quality"]["status"] == "incomplete"
    assert executor.llm_adapter.call_with_tools.call_count == 2
    assert "未经核实的肯定结论" not in answer["content"]
    assert "2025-02-11 公告" in answer["content"] and "2025-02-12 公司回复" in answer["content"]
    overview = asyncio.run(agent.get_agent_trace_session(answer["session_id"], overview=True))["result"]
    full = asyncio.run(agent.get_agent_trace_run(overview["details_run_id"]))["result"]
    assert full["content"] == answer["content"]
    assert full["report_quality"]["evidence_audit"]["disagreements"][0]["topic"] == "合作"


def test_single_issuer_disclosure_auto_routes_without_stealing_trade_questions():
    for q, expected in [("核对优刻得688158在2025年2月11日的公告原文，是否合作？", True),
                        ("优刻得688158公告原文显示什么，现在能买入吗", False)]:
        ctx = agent._build_trace_context(
            request=agent.AgentTraceRunRequest(message=q, inject_portfolio_context=False), config=agent.get_config())
        assert bool(ctx.get("research_plan")) == expected


def test_duplicate_search_keeps_cross_page_negation_instead_of_first_hit():
    from src.agent.trace_research import _disclosure_notes
    base = dict(page=1, end_page=1, title="公告", stock_code="000001", ann_date="2025-12-01",
                url="https://example.org/a.pdf#page=1")
    calls = [dict(tool="research_disclosure", success=True, result_json=dict(items=[dict(
        base, excerpt=quote, end_page=page, check_negation=page == 2)]))
        for quote, page in [("股票交易异常波动", 1), ("未直接或间接持有股权", 2), ("仅提供模型适配", 1)]]
    notes = _disclosure_notes(calls)
    assert "未直接或间接持有" in notes and "第1–2页" in notes and "适配" in notes


def test_latest_theme_cannot_be_forced_into_history_by_tool_arguments(monkeypatch):
    from src.agent.trace_research import _registry
    hits = []

    def fetch(api, **kw):
        hits.append(api)
        return []

    monkeypatch.setattr("src.agent.research_themes._fetch", fetch)
    q = "Deepseek IPO概念关联股票，按优先级列出前10"
    spec = plan(q)
    reg = _registry(ToolRegistry(), spec)
    reg.execute("research_theme_members", theme="Deepseek", trade_date=spec["as_of"])
    assert hits == ["dc_index", "ths_index"]
    assert not plan("2025年2月11日" + q)["current_theme"]


def test_chart_bound_to_original_question_after_shorter_lookups():
    from src.agent.trace_research import _requested_chart, _return_summary
    q = "统计样本600519最近20个完整交易日的累计涨幅和上涨天数，列明区间、起止收盘价和计算口径。"
    registry = ToolRegistry()
    registry.register(ToolDefinition("get_daily_history", "行情", [], lambda **kw: {"data": [
        {"date": f"2026-01-{i:02}", "close": i + 99} for i in range(1, 22)]}))
    calls = [dict(tool="research_returns", result_json=_returns(registry, code, n), success=True)
             for code, n in [("600519", 20), ("600519", 11), ("000001", 20)]]
    data = _requested_chart(q, calls)
    assert data["periods"] == 20 and data["code"] == "600519"
    assert "+20.00%" in _return_summary(q, data)
    assert not _return_summary(q + "请逐日分析。", data)


def test_industry_duplicate_levels_only_merged_when_snapshots_match():
    from src.agent.trace_research import _unique_industries
    row = dict(name="行业Ⅱ", change_pct=3, market_cap=100, rising_count=1, falling_count=0, leading_stock="甲")
    tick = dict(row, name="行业Ⅲ")
    assert _unique_industries([row, tick])[0]["name"] == "行业"
    assert len(_unique_industries([row, dict(tick, market_cap=99)])) == 2
    assert row["name"] == "行业Ⅱ"


def test_pure_scenario_avoids_live_sampling_and_keeps_review():
    q = "如果人民币升值5%，对航空和出口企业影响如何？请举例。"
    e = executor_with(LLMResponse(content="假设每美元7元，下降5%后为6.65元。"),
                      LLMResponse(content='{"missing":[]}'))
    r = run_research(e, q, {"research_plan": plan(q)}, None)
    assert r.success and r.report_quality["reviewed"] and not r.report_quality["available_tools"]
    assert not plan(q + "结合最新公告。")["illustration"]


def test_repair_reserves_independent_review_when_two_steps_remain():
    q = "今天市场表现如何"
    executor = executor_with(
        LLMResponse(tool_calls=[ToolCall("a", "get_market_indices", {})]),
        LLMResponse(tool_calls=[ToolCall("b", "get_market_indices", {})]),
        LLMResponse(content="初稿"),
        LLMResponse(content='{"missing":["请说明口径"]}'),
        LLMResponse(content="本次返回的点位为123。"),
        LLMResponse(content='{"missing":[]}'),
    )
    result = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert result.total_steps == 6 and result.report_quality["reviewed"]
    assert result.report_quality["repair_attempted"] and result.report_quality["status"] == "ok"
    assert not executor.llm_adapter.call_with_tools.call_args_list[4].args[1]


def test_theme_gap_answer_uses_relevant_snapshot_not_reviewer_worklist(monkeypatch):
    def lookup(api, **params):
        if api.startswith("dc"):
            return []
        if api == "ths_index":
            return [dict(ts_code="A", name="样本概念")]
        return [dict(ts_code="A", con_code="600001.SH", con_name="甲")]

    monkeypatch.setattr("src.agent.research_themes._fetch", lookup)
    q = "样本IPO概念关联股票，列出前10"
    executor = executor_with(LLMResponse(tool_calls=[ToolCall("a", "research_theme_members", {"theme": "样本"})]),
                             LLMResponse(content="未经核对的排名"))
    executor.max_steps = 2
    result = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert result.report_quality["status"] == "incomplete"
    assert "同花顺最新快照 1 家" in result.content and "未经核对的排名" not in result.content
    assert "每个名次单独一行" not in result.content
