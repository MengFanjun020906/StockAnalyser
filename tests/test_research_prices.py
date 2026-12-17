"""Synthetic price histories, including index vs stock collisions and incomplete evidence."""
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.agent.llm_adapter import LLMResponse, ToolCall
from src.agent.research_evidence import assess
from src.agent.research_prices import close_stats, index_returns, index_window, verified_path
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import _requested_chart, _return_summary, _returns, plan, run_research


def rows(prices):
    return [dict(date=f"2025-01-{day:02}", close=p) for day, p in enumerate(prices, 1)]


def test_recalculate_multi_metric_request_without_dropping_followups():
    q = "000001近三个交易日的区间收益和波动率及最大回撤是多少？"
    data = dict(close_stats(rows([100, 110, 99, 99])), code="000001")
    assert data["daily_volatility_pct"] == 10
    assert data["annual_volatility_pct"] == 158.75
    assert data["max_drawdown_pct"] == -10 and data["peak_date"] == "2025-01-02"
    assert data["trough_date"] == "2025-01-03"
    text = _return_summary(q, data)
    assert "-1.00%" in text and "10.00%" in text and "158.75%" in text and "最大回撤" in text
    assert not _return_summary(q + "请解释变化原因", data)
    assert not _return_summary("结合新闻分析" + q, data)
    for key in ("max_drawdown_pct", "daily_volatility_pct", "return_pct", "flat_days", "end"):
        wrong = dict(data, **{key: 777})
        assert not verified_path(wrong)
        assert not _return_summary(q, wrong)
        assert assess(plan(q), q, "", [dict(tool="research_returns", result_json=wrong)])["gaps"]


def test_no_fabricated_volatility_or_zero_peak_dates():
    data = close_stats(rows([10, 10]))
    assert data["max_drawdown_pct"] == 0 and data["peak_date"] is None
    assert data["daily_volatility_pct"] is None
    q = "000001过去一个交易日波动率是多少？"
    assert not _return_summary(q, dict(data, code="000001"))
    assert assess(plan(q), q, "", [dict(tool="research_returns", result_json=dict(data, code="000001"))])["gaps"]
    assert close_stats(rows([10, 10, 10]))["daily_volatility_pct"] == 0


def test_wrong_stock_and_misaligned_dates_are_rejected():
    base = ToolRegistry()
    base.register(ToolDefinition("get_daily_history", "日线", [], lambda **kw: dict(code="000002", data=rows([1, 2, 3]))))
    assert _returns(base, "000001", 2).get("error")
    q = "比较000001与000002近两个交易日的最大回撤"
    calls = [dict(tool="research_returns", success=True, result_json=dict(close_stats(series), code=code))
             for series, code in [(rows([1, 2, 3]), "000001"), (rows([1, 2, 3, 4])[1:], "000002")]]
    assert assess(plan(q), q, "", calls)["gaps"]
    assert not _requested_chart(q, calls)
    calls[1]["result_json"] = dict(close_stats(rows([3, 2, 1])), code="000002")
    assert not assess(plan(q), q, "", calls)["gaps"]


def index_tools(code, error=""):
    registry = ToolRegistry()
    calendar = [dict(cal_date=f"2025010{i}", is_open=1, pretrade_date="20250103") for i in (6, 7, 8)]
    prices = [dict(ts_code=code, trade_date=f"2025010{i}", close=p)
              for i, p in [(8, 97), (7, 90), (6, 95), (3, 100)]]
    if error == "wrong":
        prices[-1]["ts_code"] = "000001.SZ"
    if error == "gap":
        prices.pop(2)
    if error == "calendar":
        calendar.pop(1)
    if error == "baseline":
        prices.pop()
    if error == "future":
        prices[0]["trade_date"] = "20250109"
    registry.register(ToolDefinition("get_tushare_trade_calendar", "日历", [],
                                     lambda **kw: dict(status="ok", items=calendar)))
    registry.register(ToolDefinition("get_tushare_index_daily", "指数日线", [],
                                     lambda **kw: dict(status="ok", items=prices)))
    return registry


@pytest.mark.parametrize("error", ["gap", "wrong", "calendar", "baseline", "future"])
def test_index_requires_matching_calendar_and_security(error):
    window = index_window("上证指数本周最大回撤是多少？", datetime(2025, 1, 8, 16))
    assert index_returns(index_tools(window["code"], error), window).get("error")


@pytest.mark.parametrize("index", ["上证指数", "深证成指", "沪深300", "科创50", "创业板指", "上证50"])
def test_index_answer_uses_prices_even_if_model_gives_wrong_number(index):
    q = index + "本周最大回撤是多少？"
    window = index_window(q, datetime(2025, 1, 9, 11))
    assert window["start"] == "2025-01-06" and window["end"] == "2025-01-08"
    spec = dict(plan(q), index_window=window, as_of="2025-01-09")
    assert [s["key"] for s in spec["evidence_plan"]] == ["returns"]
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("1", "research_returns", {})]), LLMResponse(content="最大回撤73%。")]
    executor = SimpleNamespace(max_steps=6, tool_registry=index_tools(window["code"]), llm_adapter=adapter)
    result = run_research(executor, q, {"research_plan": spec}, None)
    assert result.success and result.report_quality["recomputed"]
    assert "73%" not in result.content and "10.00%" in result.content
    assert "2025-01-03" in result.content and "2025-01-07" in result.content and "元" not in result.content
    assert result.report_quality["chart"]["code"] == window["code"]


def test_calendar_month_and_ambiguous_requests():
    now = datetime(2025, 1, 6, 9)
    month = index_window("沪深300上月涨幅", now)
    assert month["start"] == "2024-12-01" and month["end"] == "2024-12-31"
    assert not index_window("比较沪深300和创业板指本周回撤", now)
    assert not index_window("沪深300本月和上月回撤", now)
    assert not index_window("000001本周涨幅", now)
    assert index_returns(ToolRegistry(), index_window("上证指数本周最大回撤", now)).get("error")


def test_no_stock_substitution_if_index_provider_is_missing():
    q = "上证指数上周最大回撤是多少？"
    adapter = Mock()
    adapter.call_with_tools.side_effect = [
        LLMResponse(tool_calls=[ToolCall("1", "get_daily_history", {"stock_code": "000001"})]),
        LLMResponse(content="回撤为73%。"), LLMResponse(content='{"missing":[]}')]
    base = ToolRegistry()
    base.register(ToolDefinition("get_daily_history", "日线", [], lambda **kw: {"code": "000001", "data": rows([100, 27])}))
    executor = SimpleNamespace(max_steps=3, tool_registry=base, llm_adapter=adapter)
    result = run_research(executor, q, {"research_plan": plan(q)}, None)
    assert not result.success and result.report_quality["status"] == "incomplete"
    assert "73%" not in result.content and not result.report_quality["chart"]
    assert "research_returns" not in result.report_quality["available_tools"]


def test_multiple_drawdowns_against_all_prior_peaks():
    from itertools import product
    from math import sqrt

    for path in product((10, 12, 15), repeat=5):
        result = close_stats(rows(path))
        dd = min(price / previous - 1 for i, price in enumerate(path) for previous in path[:i + 1])
        daily = [(b - a) / a for a, b in zip(path, path[1:])]
        avg = sum(daily) / len(daily)
        sigma = sqrt(sum((r - avg) ** 2 for r in daily) / (len(daily) - 1))
        assert result["max_drawdown_pct"] == pytest.approx(100 * dd, abs=0.005)
        assert result["daily_volatility_pct"] == pytest.approx(100 * sigma, abs=0.005)
        assert result["annual_volatility_pct"] == pytest.approx(100 * sigma * sqrt(252), abs=0.005)
