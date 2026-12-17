"""Cross-domain regressions with synthetic issuers and evidence, independent of live services."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.research_evidence import assess
from src.agent.research_execution import ResearchExecution
from src.agent.research_statements import TOOL, statement_table
from src.agent.runner import _structured_trace_result
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import _review_material, _theme_gap_summary, _usable_evidence, plan, run_research


def statement_payload(*rows):
    return {"status": "ok", "blocks": {
        "income": {"status": "ok", "items": [{"summary": "无关字段" * 600}]},
        "cashflow": {"status": "ok", "items": list(rows)},
        "balancesheet": {"status": "failed", "items": [{"money_cap": 999}]},
    }}


def cash(code, value):
    return dict(ts_code=code, ann_date="20250410", end_date="20241231", n_cashflow_act=value)


def test_annual_statements_visible_to_review_and_regenerated_on_review_failure():
    q = "比较600011和000022的2024年报经营活动现金流量净额，相差多少亿元？"
    rows = [cash("600011.SH", 345678910), cash("000022.SZ", -100000000)]
    registry = ToolRegistry()
    registry.register(ToolDefinition(TOOL, "报表", [], lambda: statement_payload(*rows)))
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("1", TOOL, {})]),
        LLMResponse(content="两者相差九亿。"),
        LLMResponse(content='{"missing":["金额错误"]}'),
    ]
    result = run_research(SimpleNamespace(max_steps=3, tool_registry=registry, llm_adapter=adapter),
                          q, {"research_plan": plan(q)}, None)
    assert result.success and result.report_quality["status"] == "incomplete"
    assert "4.4568" in result.content and "九亿" not in result.content
    material = _review_material(result.tool_calls_log[0])
    assert material["cashflow"] == rows and "balancesheet" not in material
    assert "345678910" in str(adapter.call_with_tools.call_args.args[0])
    assert _structured_trace_result(TOOL, json.dumps(statement_payload(*rows))) is None


@pytest.mark.parametrize("mutation", ["missing", "wrong_issuer", "wrong_period", "conflict", "future", "empty", "nonfinite"])
def test_statement_identity_period_and_amount(mutation):
    q = "000002在2024年年报的经营现金流是多少？"
    spec = plan(q)
    r = cash("000002.SZ", 0)
    items = [r, dict(r)]
    if mutation == "missing":
        del r["n_cashflow_act"]
    if mutation == "wrong_issuer":
        r["ts_code"] = "000003.SZ"
    if mutation == "wrong_period":
        r["end_date"] = "20240930"
    if mutation == "future":
        r["f_ann_date"] = "20991231"
    if mutation == "empty":
        r["n_cashflow_act"] = None
    if mutation == "nonfinite":
        r["n_cashflow_act"] = "NaN"
    if mutation == "conflict":
        r["n_cashflow_act"] = 10
    else:
        items.pop()
    data = _structured_trace_result(TOOL, json.dumps(statement_payload(*items)), research=True)
    calls = [dict(tool=TOOL, success=True, result_json=data)]
    assert assess(spec, q, "", calls)["gaps"]
    assert not statement_table(spec, calls, q)
    data["blocks"]["cashflow"] = [cash("000002.SZ", 0)] * 2
    assert not assess(spec, q, "", calls)["gaps"]


def test_other_statement_blocks_and_periods():
    q = "000002的2024年半年报总资产和营业收入有多少？"
    spec = plan(q)
    row = dict(ts_code="000002.SZ", end_date="20240630", ann_date="20240819")
    blocks = {"income": [dict(row, revenue=30)]}
    calls = [dict(tool=TOOL, success=True, result_json={"blocks": blocks})]
    assert assess(spec, q, "", calls)["gaps"]
    blocks["balancesheet"] = [dict(row, total_assets=50)]
    assert not assess(spec, q, "", calls)["gaps"]


@pytest.mark.parametrize("bad", [
    {"div_proc": "预案"}, {"pay_date": "20990101"}, {"record_date": "20250704"},
    {"cash_div_tax": None, "cash_div": 0.8}, {"pay_date": None},
])
def test_implemented_dividend_needs_consistent_record(bad):
    q = "000002已实施的现金分红税前每股多少？登记日和发放日呢？"
    row = dict(ts_code="000002.SZ", ann_date="20250501", div_proc="实施", record_date="20250701",
               pay_date="20250702", cash_div_tax=1)
    call = dict(tool="get_tushare_dividend", result_json=dict(items=[row]))
    assert not assess(plan(q), q, "", [call])["gaps"]
    row.update(bad)
    assert assess(plan(q), q, "", [call])["gaps"]


def test_batch_supplier_requires_same_product_and_actual_delivery():
    q = "给X320批量供货的零件供应商前1名"
    spec = plan(q)
    row = dict(stock_code="000002", date="2025-01-02", url="https://example.org/reply")
    calls = [dict(tool="research_company_reply", success=True, result_json=dict(items=[row]))]
    for text in ["X320仅送样", "已为X3200批量供货", "Y300已批量供货，X320尚未供货",
                 "公司是X320的零件供应商", "X320有望实现批量交付", "X320尚未批量供货"]:
        row["reply"] = text
        assert assess(spec, q, "1. 000002", calls)["gaps"]
    row["reply"] = "公司是X320的零件供应商"
    audit = assess(spec, q, "1. 000002", calls)
    partial = _theme_gap_summary(q, spec, calls, audit=audit)
    assert row["reply"] in partial and row["url"] in partial and "不能证明" in partial
    row["reply"] = "公司已为X320批量交付传感器"
    assert not assess(spec, q, "1. 000002", calls)["gaps"]


def test_supplier_leads_and_dated_lookup_without_concept_list(monkeypatch):
    q = "X320零件供应商前2名"
    spec = plan(q)
    base = ToolRegistry()
    for name in ("research_news", "get_tushare_announcements", "research_disclosure"):
        base.register(ToolDefinition(name, name, [], lambda: {}))
    monkeypatch.setattr("src.agent.research_investments._issuers", lambda: {"甲乙公司": "000002"})
    flow = ResearchExecution(spec, q, base, _usable_evidence, None)
    calls = [dict(tool="research_news", success=True, result_json=dict(items=[
        dict(title="甲乙公司披露X320订单", date="2025-10-10", url="https://example.org/news")]))]
    active, _ = flow(calls, 4)
    batch = flow.prepare_batch(calls, [], 4, active)
    assert len(batch) == 1 and batch[0].arguments["stock_code"] == "000002"
    calls.append(dict(tool="get_tushare_announcements", success=True, result_json=dict(items=[
        dict(ts_code="000002.SZ", title="年度报告", ann_date="20251009")])))
    lookup = flow.disclosure_fallback(calls)
    assert len(lookup) == 1 and lookup[0].arguments["keyword"].lower() == "x320"


@pytest.mark.parametrize("q", [
    "公司中标是否代表可以确认收入，如何区分签约与履约？",
    "如何区分公司拿到订单和收到回款？",
    "公司宣布拟回购和已实施回购有什么区别？",
])
def test_explanations_do_not_require_specific_issuer_evidence(q):
    spec = plan(q)
    assert spec["quick"] and not spec["evidence_plan"]
    assert not plan(q + "给出原文出处。")["quick"]
    assert not plan(q, symbol="000002")["quick"]
    assert not plan("000002是否已经签约？请核实原文")["quick"]
