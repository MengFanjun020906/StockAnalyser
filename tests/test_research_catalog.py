"""Offline coverage for capability resolution, provenance and provider disagreements."""
import json

import pytest

from src.agent.factory import get_tool_registry
from src.agent.research_catalog import CATALOG, evidence_status, summarize_result
from src.agent.research_themes import theme_members
from src.agent.runner import compact_tool_result_for_model
from src.agent.trace_research import _check, _registry, plan


@pytest.mark.parametrize("question,expected,excluded", [
    ("两家公司的业绩预告有什么变化", "get_tushare_forecast", "get_tushare_margin_detail"),
    ("最近的限售股解禁与股东减持", "get_tushare_share_float", "get_tushare_forecast"),
    ("龙虎榜机构席位", "get_tushare_dragon_tiger_inst", "get_tushare_financial_indicators"),
    ("今天行业领涨排名", "get_sector_rankings", "get_market_capital_flow"),
    ("今天哪些行业领涨，资金流入多少", "get_market_capital_flow", "research_theme_members"),
    ("统计贵州茅台近20个交易日上涨天数", "research_returns", "get_tushare_repurchase"),
    ("人民币升值影响", "get_macro_finance_news", "get_tushare_repurchase"),
    ("DeepSeek IPO概念关联股票前10", "research_theme_members", "get_market_capital_flow"),
])
def test_catalog(question, expected, excluded):
    base = get_tool_registry()
    before = base.list_names()
    registry = _registry(base, plan(question))
    assert expected in registry and excluded not in registry
    assert "get_portfolio_snapshot" not in registry
    assert before == base.list_names()


def test_catalog_no_dead_names():
    base = get_tool_registry()
    assert not _registry(base, plan("什么是市盈率"))
    assert {name for c in CATALOG for name in c.tools} - set(base.list_names()) == {
        "research_theme_members", "research_news", "research_returns", "research_disclosure",
        "research_segments", "research_company_reply"}


def fixture_fetch(api, **params):
    dc = api.startswith("dc")
    board = "BK1188.DC" if dc else "886100.TI"
    stamp = {"trade_date": "20261211"} if dc else {}
    if api.endswith("_index"):
        return [dict(name="DeepSeek概念", ts_code=board, **stamp)]
    start = 1 if dc else 200
    return [dict(ts_code=board, con_code=f"{i:06}.SZ", name=str(i), con_name=str(i), **stamp)
            for i in range(start, start + 250)]


def test_theme_paging_and_snapshot_scope(monkeypatch):
    calls = []

    def fetch(api, **params):
        calls.append(api)
        return fixture_fetch(api, **params)

    monkeypatch.setattr("src.agent.research_themes._fetch", fetch)
    spec = dict(plan("DeepSeek概念股"), as_of="2026-12-11")
    registry = _registry(get_tool_registry(), spec)
    tool = "research_theme_members"
    page = registry.execute(tool, theme="Deepseek", limit=50)
    assert page["total_rows"] == 449 and page["overlap"] == 51
    assert page["items"][0]["code"] == "000200.SZ"
    assert len(json.loads(compact_tool_result_for_model(tool, json.dumps(page)))["result"]["items"]) == 50
    codes = []
    while True:
        codes.extend(row["code"] for row in page["items"])
        if page["next_offset"] is None:
            break
        page = registry.execute(tool, theme="DeepSeek概念股", offset=page["next_offset"], limit=50)
    assert len(codes) == len(set(codes)) == 449 and len(calls) == 4
    _registry(get_tool_registry(), spec).execute(tool, theme="DeepSeek")
    assert len(calls) == 8


def test_no_snapshot_for_history():
    def historical(api, **params):
        assert api.startswith("dc")
        return fixture_fetch(api, **params)

    result = theme_members("DeepSeek", "2026-12-14", "2026-12-11", fetch=historical)
    assert result["total_rows"] == 250 and result["ths_count"] is None
    assert theme_members("DeepSeek", "2026-12-14", "2026-12-10", fetch=historical)["status"] == "empty"
    assert theme_members("DeepSeek", "2026-12-14", "2026-12-15", fetch=historical)["status"] == "invalid"


def test_partial_provider_no_leaks_or_false_corroboration():
    def fetch(api, **params):
        if api == "dc_index":
            raise RuntimeError("权限不足 private-value")
        return fixture_fetch(api, **params)

    result = theme_members("DeepSeek", "2026-12-11", fetch=fetch)
    assert result["status"] == "partial" and result["overlap"] is None
    assert result["source_chain"][0]["result"] == "denied" and "private-value" not in str(result)
    calls = [dict(tool="research_theme_members", success=True, result_json=result)]
    assert _check("有持股", calls, plan("DeepSeek参股公司有哪些"), [])


@pytest.mark.parametrize("payload,status", [
    ({"data": 0}, "ok"), ({"items": []}, "empty"), ({"items": [{"amount": 0}]}, "ok"),
    ({"status": "timeout"}, "timeout"), ({"status": "failed"}, "failed"),
    ({"items": [1], "degraded": True}, "partial"), ({"success": False}, "failed"),
])
def test_evidence_status(payload, status):
    assert evidence_status(payload) == status


def test_safe_summary():
    result = {"status": "partial", "items": [{"source": "cninfo"}],
              "source_chain": [{"provider": "a", "params": "secret", "endpoint": "secret"}]}
    summary = summarize_result(dict(success=True, tool="sample"), json.dumps(result))
    assert summary == dict(tool="sample", status="partial", sources=["cninfo", "a"])


@pytest.mark.parametrize("missing", ["empty", "timeout"])
def test_partial_snapshot_does_not_refetch_failed_directory_on_every_page(monkeypatch, missing):
    calls = []

    def fetch(api, **params):
        calls.append(api)
        if api == "dc_index":
            if missing == "timeout":
                raise TimeoutError
            return []
        return fixture_fetch(api, **params)

    monkeypatch.setattr("src.agent.research_themes._fetch", fetch)
    registry = _registry(get_tool_registry(), plan("样本概念"))
    for offset in range(0, 250, 50):
        data = registry.execute("research_theme_members", theme="DeepSeek", limit=50, offset=offset)
        assert data["status"] == "partial" and data["source_chain"][0]["result"] == missing
        assert data["total_rows"] == 250
    assert len(calls) == 3
