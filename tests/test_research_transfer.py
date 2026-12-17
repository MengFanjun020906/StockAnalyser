"""Offline cross-topic regression set. These cases measure routing and evidence, not model quality."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from api.v1.endpoints import agent
from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.research_catalog import summarize_result
from src.agent.research_evidence import assess
from src.agent.runner import compact_tool_result_for_model
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import _check, _theme_gap_summary, plan


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "_classify_trace_report_intent_with_mimo", lambda _: (None, {}))
    monkeypatch.setattr(agent, "_trace_artifact_root", lambda: tmp_path)
    monkeypatch.setattr(agent, "_ingest_trace_to_graphiti", Mock())
    monkeypatch.setattr(agent.user_service, "record_audit", Mock())
    monkeypatch.setattr(agent, "get_config", lambda: SimpleNamespace(
        is_agent_available=lambda: True, report_language="zh", database_path=str(tmp_path / "test.db")))


@pytest.mark.parametrize("question,expected", [
    ("000333最近20个交易日涨了多少，收涨几天？", "returns"),
    ("对比000333与000651最近20个交易日的累计涨幅和上涨天数", "returns"),
    ("002594最近一笔回购进展，实际花了多少钱？", "repurchase"),
    ("600036最近一次现金分红每股多少？", "dividend"),
    ("300750近期解禁规模和日期", "share_float"),
    ("600030最近5日融资余额怎样变化？", "margin_detail"),
    ("000725本周龙虎榜机构净买入多少？", "dragon_tiger_inst"),
    ("002475下一期业绩预告上下限", "forecast"),
    ("为什么实际利率上行影响黄金？", "-"),
    ("今天哪些行业领跌？为什么？", "industry,cause"),
    ("对比000333和000651的毛利率", "profit"),
    ("人形机器人供应商前3，有哪些公告证据", "ranking"),
    ("002594是特斯拉的供应商吗？", "relationship"),
    ("机器人关联股票前十名，按证据强弱排序", "ranking"),
    ("帮我选3只股票", "watchlist_scan"),
    ("分析000333现在能买入吗", "entry_analysis"),
    ("000651最近有没有大宗交易？", "block_trade"),
    ("比较600036与601398的现金分红", "dividend"),
    ("什么是融资余额？", "-"),
    ("300750回购影响买点吗？", "entry_analysis"),
    ("601318的股权质押比例现在是多少？", "pledge_stat"),
    ("000063过去3个交易日融券余额是上升还是下降？", "margin_detail"),
    ("600276最近一次派息，登记日是哪天？", "dividend"),
    ("查一下002230的业绩快报和业绩预告，看看差距", "forecast,express"),
    ("300059有股东减持吗？多少股？", "holder_trade"),
    ("601888最近有没有机构席位上龙虎榜？", "dragon_tiger_inst"),
    ("比较000100、000725解禁的时间和规模", "share_float"),
    ("半导体设备订单关联公司前两名，依据是什么？", "ranking"),
    ("今天行业跌幅榜前三名", "industry"),
    ("解释一下可转债强赎", "-"),
    ("油价回落如何影响化工行业利润？", "-"),
    ("688981过去十个交易日跌了多少？", "returns"),
    ("601398去年经营现金流是多少？", "statement"),
    ("600030最近一次配股是什么时候？", "issuer"),
    ("查一下000001近一周北向持股变化", "issuer"),
    ("帮我从高股息股票中选股", "watchlist_scan"),
    ("看看000333如何设置止损", "entry_analysis"),
    ("帮我评估600036这只股票的买入风险", "entry_analysis"),
    ("300750质押率上升对股价有什么影响？", "entry_analysis"),
    ("分析一下000651这只股票", "entry_analysis"),
    # Third set, first run after routing changes. Keep each expected evidence level explicit.
    ("帮忙查证600690去年的研发投入是多少", "issuer"),
    ("300014最近一笔大宗交易的成交量和价格", "block_trade"),
    ("300122近三十个交易日的区间收益和波动率是多少？", "returns"),
    ("002415公司最近的分红方案是什么", "dividend"),
    ("查一下600900过去两年的资本开支", "issuer"),
    ("002352本月有没有新公告？", "issuer"),
    ("光伏玻璃产业链关联股票前四名，给出证据", "ranking"),
    ("对比300015和600763主营业务构成", "segments"),
    ("为什么降准对银行净息差有影响", "-"),
    ("解释一下市销率和市净率的区别", "-"),
    ("上证指数本周最大回撤是多少？", "returns"),
    ("最近有哪些行业受到原油价格波动的影响？", "-"),
    ("今天行业领涨前两名，分别因为什么？", "industry,cause"),
    ("如果铜价下跌百分之十，电缆厂利润会怎样？举例说明", "-"),
    ("688008是否与某芯片厂签约？", "relationship"),
    ("601888这只股票适合建仓吗", "entry_analysis"),
    ("想看看600009的止盈位置", "entry_analysis"),
    ("分析一下000100", "entry_analysis"),
    ("000568分红之后值得买吗？", "entry_analysis"),
    ("帮我筛选三只低波动股票", "watchlist_scan"),
])
def test_routes_without_llm(question, expected, monkeypatch):
    # Keep fuzzy-name collisions reproducible without a local name cache.
    monkeypatch.setattr("src.services.name_to_code_resolver.resolve_name_to_code",
                        lambda text, **kw: "300024" if "机器人" in text else None)
    ctx = agent._build_trace_context(request=agent.AgentTraceRunRequest(
        message=question, inject_portfolio_context=False), config=agent.get_config())
    if expected in {"entry_analysis", "watchlist_scan"}:
        assert "research_plan" not in ctx
        assert ctx["_trace_intent_resolution"]["intent"] == expected
        return
    assert ctx["agent_user_context"].report.intent == "qa"
    spec = ctx["research_plan"]
    assert [s["key"] for s in spec["evidence_plan"]] == ([] if expected == "-" else expected.split(","))
    if expected == "ranking":
        assert not ctx.get("stock_code") and not spec.get("issuer")
        assert spec["requested_count"] in {2, 3, 4, 10}


@pytest.mark.parametrize("mode", ["correct", "wrong", "future", "unrelated", "missing-value"])
def test_report_even_when_reviewer_accepts_anything(mode, monkeypatch):
    tool = "get_market_indices" if mode == "unrelated" else "get_tushare_repurchase"
    row = {"ts_code": "000002.SZ" if mode == "wrong" else "000001.SZ",
           "ann_date": "20990101" if mode == "future" else "20250102",
           "amount": None if mode == "missing-value" else 0, "vol": 100}
    registry = ToolRegistry()
    registry.register(ToolDefinition(tool, "测试", [], lambda **kwargs: {"status": "ok", "items": [row]}))
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("1", tool, {})]), LLMResponse(content="本次回购金额为零元。"),
        LLMResponse(content='{"missing":[]}')]
    executor = SimpleNamespace(max_steps=3, tool_registry=registry, llm_adapter=adapter)
    monkeypatch.setattr(agent, "_build_executor", lambda *_: executor)
    result = asyncio.run(agent.run_agent_trace(agent.AgentTraceRunRequest(
        message="000001回购实际花了多少钱？", inject_portfolio_context=False))).model_dump()
    good = mode == "correct"
    assert result["success"] == good
    assert result["report_quality"]["status"] == ("ok" if good else "incomplete")
    assert ("零元" in result["content"]) == good
    assert ("000001" in result["content"]) != good
    overview = asyncio.run(agent.get_agent_trace_session(result["session_id"], overview=True))["result"]
    full = asyncio.run(agent.get_agent_trace_run(overview["details_run_id"]))["result"]
    assert full["content"] == result["content"]
    assert full["report_quality"]["status"] == result["report_quality"]["status"]


def test_multi_issuer_and_multi_day_coverage():
    q = "对比600001和600002近两日融资余额"
    spec = plan(q)
    rows = [dict(ts_code="600001.SH", trade_date="20250102", financing_balance=0)] * 2
    calls = [dict(tool="get_tushare_margin_detail", result_json=dict(items=rows))]
    assert assess(spec, q, "", calls)["steps"][0]["missing_codes"] == ["600001", "600002"]
    rows.append(dict(ts_code="600002.SH", trade_date="20250103", financing_balance=1))
    rows.append(dict(ts_code="600002.SH", trade_date="20250102", financing_balance=0))
    assert assess(spec, q, "", calls)["steps"][0]["missing_codes"] == ["600001"]
    rows.append(dict(ts_code="600001.SH", trade_date="20250103", financing_balance=0))
    assert not assess(spec, q, "", calls)["gaps"]


def test_no_investment_instructions_or_denials_as_supply_evidence():
    q = "工业传感器供应商前一名"
    spec = plan(q)
    gap = _theme_gap_summary(q, spec, [])
    assert "交付" in gap and "基金" not in gap and "持股" not in gap
    row = dict(stock_code="000001", date="2025-01-02", url="https://example.org/source")
    calls = [dict(tool="research_company_reply", result_json=dict(items=[row]))]
    for body in ("没有向客户供货", "仅送样", "是否已供货？", "预计取得订单", "尚未签署合同", "仅持有基金份额"):
        row["reply"] = body
        assert assess(spec, q, "1. 000001 甲", calls)["gaps"]
    row["reply"] = "已批量供应工业传感器"
    assert not assess(spec, q, "1. 000001 甲", calls)["gaps"]


def test_down_rank_needs_correct_side_and_count():
    spec = plan("今天行业跌幅榜前两名")
    rows = [dict(name=name, change_pct=-1, trade_date=spec["as_of"]) for name in ("甲", "乙")]
    data = dict(top_sectors=rows, ranking_basis="按涨跌幅排序")
    calls = [dict(tool="get_sector_rankings", result_json=data, success=True)]
    assert _check("1. 甲\n2. 乙", calls, spec, [])
    data["bottom_sectors"] = rows[:1] * 2
    assert _check("1. 甲\n2. 乙", calls, spec, [])
    data["bottom_sectors"] = rows
    assert not _check("系统另附行业表", calls, spec, [])
    for q in ("前两个月", "前十个交易日", "前三季度", "前一年", "前10月"):
        assert not plan(q)["requested_count"]


def test_issuer_check_and_financial_table_survive_compaction():
    q = "000001经营现金流多少？"
    spec = plan(q)
    name = "get_tushare_financial_statements"
    row = dict(ts_code="000002.SZ", end_date="20241231", n_cashflow_act=40)
    data = dict(status="ok", stock_code="000001", blocks={"cashflow": dict(status="ok", items=[row])})
    call = dict(tool=name, success=True)
    for symbol in ["000002.SZ", "000001.SZ"]:
        row["ts_code"] = symbol
        payload = json.dumps(data)
        facts = summarize_result(call, payload)
        audit = assess(spec, q, "", [dict(call, research_evidence=facts)])
        assert bool(audit["gaps"]) == symbol.startswith("000002")
        compact = json.loads(compact_tool_result_for_model(name, payload, research=True))
        assert compact["result"]["blocks"]["cashflow"]["items"]["items"][0]["n_cashflow_act"] == 40


@pytest.mark.parametrize("question,bad,fix", [
    ("本周龙虎榜机构净买入多少？", dict(trade_date="20250103", institution_net_inflow=7), dict(trade_date="20250106")),
    ("本周龙虎榜机构净买入多少？", dict(trade_date="20250106", net_inflow=10), dict(institution_net_inflow=7)),
    ("最近股东减持情况", dict(in_de="IN", change_vol=10), dict(in_de="DE")),
    ("业绩预告上下限", dict(net_profit_min=100), dict(net_profit_max=200)),
    ("最近分红登记日", dict(cash_div=1), dict(record_date="20250106")),
    ("融资余额和融券余额", dict(trade_date="20250106", financing_balance=10), dict(short_balance=0)),
    ("股权质押比例", dict(end_date="20241231", pledge_count=3), dict(pledge_ratio=0.01)),
])
def test_one_related_field_does_not_prove_the_requested_fact(question, bad, fix):
    question = "000001" + question
    spec = dict(plan(question), as_of="2025-01-07")
    row = dict(bad, ts_code="000001.SZ", ann_date="20250102")
    call = dict(tool=spec["evidence_plan"][0]["tools"][0], result_json=dict(items=[row]))
    assert assess(spec, question, "", [call])["gaps"]
    row.update(fix)
    assert not assess(spec, question, "", [call])["gaps"]
