# -*- coding: utf-8 -*-
"""个股新闻重要度排序：事件分类复用、来源分层、金额信号、排序与开关隔离。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.services import news_stock_rank as nsr


def _score(title: str, *, source: str = "", snippet: str = "") -> dict:
    return nsr.score_stock_news_item(
        {"title": title, "snippet": snippet, "source": source},
        stock_code="600519",
        stock_name="贵州茅台",
    )


def test_disabled_returns_original_order_and_objects() -> None:
    items = [
        {"title": "公司日常经营公告", "source": "测试"},
        {"title": "公司收到证监会立案调查", "source": "巨潮"},
    ]
    result = nsr.annotate_and_sort_stock_items(items, enabled=False)

    assert result == items
    assert result[0] is items[0]
    assert all("stock_news_rank" not in item for item in result)


def test_event_category_uses_highest_base_score_across_all_categories() -> None:
    # 同时命中“净利润”（财报）与“立案调查”（监管处罚），应取更高的监管处罚分。
    rank = _score("公司净利润下滑，同时收到证监会立案调查", source="巨潮")

    assert rank["event_category"] == "监管处罚"
    assert "财报" in rank["event_categories"]
    assert rank["base_score"] == 95
    assert rank["event_type"] == "regulatory_risk"
    assert rank["display_only"] is True
    assert rank["rule_version"] == nsr.RULE_VERSION


def test_source_tier_and_magnitude_adjustments() -> None:
    official = _score("公司公告：拟减持不超过1%股份", source="巨潮资讯")
    assert official["source_tier"] == "official"
    assert official["source_adjustment"] == 15
    assert "amount:1%" in official["magnitude_flags"]
    assert official["magnitude_adjustment"] == 5
    assert official["score"] == 85

    authoritative = _score("公司签订3.5亿元重大合同", source="证券时报")
    assert authoritative["source_tier"] == "authoritative"
    assert authoritative["source_adjustment"] == 8
    assert authoritative["magnitude_adjustment"] == 13
    assert authoritative["score"] == 91

    rumor = _score("网传公司将被收购", source="雪球")
    assert rumor["source_tier"] == "rumor"
    assert rumor["source_adjustment"] == -15
    assert rumor["score"] == 70


def test_unknown_source_adds_nothing() -> None:
    rank = _score("公司发布日常经营公告", source="未知来源")

    assert rank["source_tier"] == nsr.SOURCE_TIER_UNKNOWN
    assert rank["source_adjustment"] == 0
    assert rank["magnitude_adjustment"] == 0


def test_annotate_and_sort_is_stable_and_descending() -> None:
    items = [
        {"title": "网传公司将被收购", "source": "雪球"},
        {"title": "公司收到证监会立案调查", "source": "巨潮"},
        {"title": "公司签订3.5亿元重大合同", "source": "证券时报"},
        {"title": "公司发布日常经营公告", "source": "测试"},
    ]
    result = nsr.annotate_and_sort_stock_items(items, enabled=True)

    scores = [item["stock_news_rank"]["score"] for item in result]
    assert scores == sorted(scores, reverse=True)
    assert [item["title"] for item in result][:3] == [
        "公司收到证监会立案调查",
        "公司签订3.5亿元重大合同",
        "网传公司将被收购",
    ]
    assert len(result) == len(items)
    # 原始输入不被修改
    assert all("stock_news_rank" not in item for item in items)


def test_handler_prefers_stock_rank_over_market_triage(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.agent.tools import search_tools

    response = SimpleNamespace(
        success=True,
        results=[
            SimpleNamespace(
                title="网传公司将被收购",
                snippet="",
                summary=None,
                url="https://example.com/a",
                source="雪球",
                published_date="2026-11-26",
            ),
            SimpleNamespace(
                title="公司收到证监会立案调查",
                snippet="",
                summary=None,
                url="https://example.com/b",
                source="巨潮",
                published_date="2026-11-26",
            ),
        ],
        unverified_results=[],
        query="贵州茅台 新闻",
        provider="test",
        result_state="verified_recent",
        search_window_days=7,
        window_attempts=[],
    )

    monkeypatch.setattr(
        search_tools,
        "_get_search_service",
        lambda: SimpleNamespace(is_available=True, search_stock_news=lambda *a, **k: response),
    )
    monkeypatch.setattr(search_tools, "_persist_news_response", lambda **kwargs: None)
    monkeypatch.setattr(search_tools, "_stock_news_rank_enabled", lambda: True)
    monkeypatch.setattr(search_tools, "_news_triage_sort_enabled", lambda: True)

    payload = search_tools._handle_search_stock_news("600519", "贵州茅台")

    assert payload["stock_news_rank_sorted"] is True
    assert "news_triage_sorted" not in payload
    assert payload["results"][0]["title"] == "公司收到证监会立案调查"
    assert payload["results"][0]["stock_news_rank"]["score"] > payload["results"][1]["stock_news_rank"]["score"]


def test_handler_comprehensive_intel_reorders_llm_items_by_stock_rank(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.agent.tools import search_tools

    response = SimpleNamespace(
        success=True,
        results=[
            SimpleNamespace(
                title="网传公司将被收购",
                snippet="",
                summary=None,
                source="雪球",
                published_date="2026-11-26",
            ),
            SimpleNamespace(
                title="公司收到证监会立案调查",
                snippet="",
                summary=None,
                source="巨潮",
                published_date="2026-11-26",
            ),
        ],
    )
    intel_results = {"latest_news": response}

    monkeypatch.setattr(
        search_tools,
        "_get_search_service",
        lambda: SimpleNamespace(
            is_available=True,
            search_comprehensive_intel=lambda **kwargs: intel_results,
        ),
    )
    monkeypatch.setattr(search_tools, "_persist_news_response", lambda **kwargs: None)
    monkeypatch.setattr(
        search_tools,
        "_preprocess_intel_with_llm",
        lambda items, name, timeout_seconds=4.0: {
            "items": [{"title": item["title"]} for item in items],
            "key_signals": [],
            "overall_sentiment": "unknown",
        },
    )
    monkeypatch.setattr(search_tools, "_stock_news_rank_enabled", lambda: True)
    monkeypatch.setattr(search_tools, "_news_triage_sort_enabled", lambda: True)

    payload = search_tools._handle_search_comprehensive_intel("600519", "贵州茅台")

    assert payload["stock_news_rank_sorted"] is True
    assert payload["intel"]["items"][0]["title"] == "公司收到证监会立案调查"
    # report 仍由市场 triage 开关控制，个股排序不改变该契约。
    assert "report" in payload
    assert "news_triage_sorted" in payload
