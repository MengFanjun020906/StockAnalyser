"""Regression cases for multi-hop research. All issuer and fund examples are synthetic."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.research_disclosures import _extract
from src.agent.research_evidence import assess
from src.agent.research_investments import investment_kind, investment_leads
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import plan, run_research


Q = "样本科技IPO概念关联股票前2"
DAY = "2025-01-08"
URL = "https://static.cninfo.com.cn/finalpage/2025-01-08/1222502508.PDF"
PAGES = ["证券代码：000001。出资人持有基金份额。",
         "甲乙丙丁已通过合伙企业间接投资于样本科技有限公司（以下简称“标的公司”），基金间接占比0.80%。",
         "公司通过甲乙丙丁间接投资标的公司，穿透持股比例为0.012%，对业绩不构成重大影响。"]


def news():
    return dict(tool="research_news", success=True, result_json=dict(items=[
        dict(title="甲公司通过甲乙丙丁基金间接投资样本科技，上市计划尚未确认", date=DAY,
             snippet="甲公司公告认购甲乙丙丁基金份额。", url="https://example.org/article")]))


def test_percentage_is_linked_to_issuer_and_distinct_page():
    row = _extract(PAGES, "样本科技", "000001")[0][0]
    assert row["page"] == 2 and row["issuer_stake"]["page"] == 3
    assert row["issuer_stake"]["percent"] == "0.012"
    calls = [news(), dict(tool="research_theme_members", arguments=dict(theme="样本科技")),
             dict(tool="research_disclosure", result_json=dict(items=[
                 dict(row, stock_code="000001", ann_date=DAY, url=URL)]))]
    question = Q.replace("前2", "前1")
    for ratio, covered in [("0.80%", False), ("0.012%", True)]:
        audit = assess(plan(question), question, "1. 000001 间接持股 " + ratio, calls)
        assert audit["steps"][-1]["covered"] is covered
    assert assess(plan(Q), Q, "1. 000001", calls)["gaps"]


@pytest.mark.parametrize("change", ["若", "预计", "其他", "子"])
def test_never_inherit_a_hypothetical_or_different_issuer_stake(change):
    pages = PAGES[:2] + [change + PAGES[-1]]
    assert not _extract(pages, "样本科技", "000001")[0][0].get("issuer_stake")


def test_ambiguous_alias_and_denial_never_qualify():
    pages = PAGES + ["另一公司（以下简称“标的公司”）"]
    assert not _extract(pages, "样本科技", "000001")[0][0].get("issuer_stake")
    assert investment_kind("未持有样本科技股权。", "样本科技") == "否定表述"
    assert not investment_kind("是否投资于样本科技", "样本科技")
    assert not investment_kind("仅适配样本科技", "样本科技")


def test_missing_issuer_from_theme_can_reach_filing_and_incomplete_answer(monkeypatch):
    monkeypatch.setattr("src.agent.research_investments._issuers", lambda: {"甲公司": "000001"})
    assert not investment_leads([news()], "样本科技", "2024-01-01")
    monkeypatch.setattr("src.agent.research_themes.theme_members", lambda *a, **kw: dict(
        status="ok", items=[dict(code="000002.SZ", name="乙公司")], total_rows=1))
    monkeypatch.setattr("src.agent.trace_research._news", lambda **kwargs: news()["result_json"])
    monkeypatch.setattr("src.agent.research_disclosures._pages", lambda _: PAGES)
    registry = ToolRegistry()
    index = Mock(return_value=dict(status="ok", items=[dict(ts_code="000001.SZ", name="甲公司", url=URL,
                 ann_date="20250108 17:18:28", title="共同投资进展公告")]))
    registry.register(ToolDefinition("get_tushare_announcements", "目录", [], index))
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("a", "research_theme_members", {"theme": "样本科技"}),
                                ToolCall("b", "research_news", {"query": Q})]),
        LLMResponse(content="提前作答"),
        LLMResponse(content="仍未取证"),
        LLMResponse(tool_calls=[ToolCall("c", "research_news", {"query": "不再重复搜新闻"})]),
        LLMResponse(content="1. 000001 持股0.80%"),
    ]
    executor = SimpleNamespace(tool_registry=registry, llm_adapter=adapter, max_steps=6)
    result = run_research(executor, Q, {"research_plan": plan(Q)}, None)
    assert index.call_args_list[0].kwargs["stock_code"] == "000001"
    assert index.call_args_list[0].kwargs["end_date"] == "20250115"
    assert result.report_quality["status"] == "incomplete" and adapter.call_with_tools.call_count == 5
    assert "0.012%" in result.content and "0.80%" not in result.content and "第3页" in result.content
    assert result.report_quality["evidence_audit"]["investment_rows"][0]["name"] == "甲公司"


def test_fund_alone_cannot_verify_the_ultimate_target(monkeypatch):
    from src.agent.research_disclosures import read_disclosure
    from src.agent.research_investments import investment_rows

    monkeypatch.setattr("src.agent.research_disclosures._pages",
                        lambda _: ["证券代码：000001。公司认购甲乙丙丁基金份额，完成备案。"])
    base = ToolRegistry()
    base.register(ToolDefinition("get_tushare_announcements", "目录", [], lambda **kw: dict(
        items=[dict(ts_code="000001.SZ", url=URL, ann_date=DAY, title="投资公告")])))
    data = read_disclosure(base, "000001", DAY, "样本科技", DAY, fund_names=["甲乙丙丁"])
    calls = [dict(tool="research_disclosure", result_json=data), news(),
             dict(tool="research_theme_members", arguments={"theme": "样本科技"})]
    assert investment_rows(calls, "样本科技", DAY)[0]["kind"] == "基金披露"
    assert "000001" in assess(plan(Q), Q, "1. 000001 受益", calls)["steps"][-1]["missing_codes"]


@pytest.mark.parametrize("code, wording, day, allowed", [
    ("000001", "已完成", "2025-01-09", True),
    ("000002", "已完成", "2025-01-09", False),
    ("000001", "计划完成", "2025-01-09", False),
    ("000001", "已完成", "2025-01-07", False),
    ("000001", "已完成", "2025-01-12", False),
])
def test_only_pair_dated_fund_payments_with_same_issuer(code, wording, day, allowed):
    from src.agent.research_investments import investment_rows
    filing = dict(stock_code="000001", ann_date=DAY, url=URL + "#page=1", page=1, fund_only="甲乙丙丁",
                  excerpt="公司参与甲乙丙丁基金。")
    reply = dict(stock_code=code, date=day, reply=f"公司{wording}对甲乙丙丁基金的实缴出资，出资份额为2亿元。",
                 url="https://irm.cninfo.com.cn/ircs/question/questionDetail?questionId=123456")
    calls = [dict(tool="research_disclosure", result_json=dict(items=[filing])),
             dict(tool="research_company_reply", result_json=dict(items=[reply]))]
    row = investment_rows(calls, "样本科技", "2025-01-10")[0]
    assert ("2亿元" in row["note"]) is allowed
    assert ("公司回复" in row["link"]) is allowed
    assert row["kind"] == "基金披露" and "待核实" in row["note"]


def test_fund_followup_has_no_duplicate_queries_and_respects_active_scope():
    from src.agent.research_execution import ResearchExecution

    controller = ResearchExecution(plan(Q), Q, ToolRegistry(), lambda _: True, None)
    controller.history.append({})
    controller.investments = {
        "000001": {"funds": ["甲乙丙丁"]}, "000002": {"funds": ["另一个基金"]},
        "600001": {"funds": ["沪市基金"]},
    }
    batch = [ToolCall(code, "research_disclosure",
                      dict(stock_code=code, keyword="样本科技", title_contains="基金投资进展"))
             for code in controller.investments]
    seen = [dict(tool="research_company_reply", arguments={"stock_code": "000002", "keyword": "另一个基金"})]
    assert len(controller.prepare_batch(seen, batch, 2, {"research_disclosure"})) == 3
    selected = controller.prepare_batch(seen, batch, 2, {"research_disclosure", "research_company_reply"})
    assert len(selected) == 4
    assert selected[-1].arguments == {"stock_code": "000001", "keyword": "甲乙丙丁"}
    assert controller.history[-1]["supplemented"] == ["000001"]
