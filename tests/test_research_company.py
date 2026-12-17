from unittest.mock import Mock

import pytest

from src.agent import research_company as company


def test_segment_switch_does_not_mix_periods_or_types(monkeypatch):
    monkeypatch.setattr("data_provider.tushare_client.build_tushare_http_client",
                        Mock(side_effect=RuntimeError("权限不足")))
    row = dict(SECURITY_CODE="600519", MAINOP_TYPE="2", ITEM_NAME="测试", MAIN_BUSINESS_INCOME=0,
               REPORT_DATE="2025-06-30 00:00:00")
    monkeypatch.setattr(company, "_json", lambda *a, **kw: dict(zygcfx=[
        row, dict(row, SECURITY_CODE="000001"), dict(row, MAINOP_TYPE="3"), dict(row, REPORT_DATE="2025-12-31")]))
    result = company.segments("600519", "2025-06-30", "2026-12-15")
    assert result["status"] == "ok" and result["source_chain"][0]["result"] == "denied"
    assert result["items"] == [{"segment": "测试", "revenue_cny": 0}]


@pytest.mark.parametrize("period", ["2030-01-01", "2025-07-01", "bad"])
def test_invalid_period(period):
    assert company.segments("600519", period, "2026-12-15")["status"] == "invalid"


def test_no_second_source_when_primary_succeeds(monkeypatch):
    fetch = Mock(return_value=[("示例", 10)])
    monkeypatch.setattr(company, "_segments", fetch)
    result = company.segments("600519", "20250630", "2026-12-15")
    assert result["source"] == "tushare:fina_mainbz" and fetch.call_count == 1


@pytest.mark.parametrize("code,stamp,available", [
    ("002594", 1796982664000, True), ("000001", 1796982664000, False),
    ("002594", None, False), ("002594", 1996982664000, False),
])
def test_irm_returns_only_verified_replies(monkeypatch, code, stamp, available):
    lookup = Mock(side_effect=[
        {"data": [{"stockCode": "002594", "secid": "id"}]},
        {"rows": [{"stockCode": "002594", "indexId": "1234567", "mainContent": "是否有订单",
                   "author": "隐私", "attachedContent": "请看回复"}]},
        {"data": {"stockCode": code, "replyContent": "暂无", "replyDate": stamp,
                  "questionContent": "是否有订单", "questioner": "隐私"}},
    ])
    monkeypatch.setattr(company, "_json", lookup)
    result = company.company_reply("002594", "2026-12-15", "订单")
    assert bool(result.get("items")) == available
    assert "隐私" not in str(result) and "是否有订单" not in str(result)
    if available:
        assert result["items"][0]["reply"] == "暂无"


def test_irm_falls_back_only_to_replies_containing_the_fund(monkeypatch):
    lookup = Mock(side_effect=[
        {"data": [{"stockCode": "002594", "secid": "id"}]},
        {"rows": [{"stockCode": "002594", "indexId": "7654321", "attachedContent": "无关回复"}]},
        {"rows": [{"stockCode": "002594", "indexId": "1234567", "attachedContent": "甲乙基金已实缴。"}]},
        {"data": {"stockCode": "002594", "replyContent": "甲乙基金已实缴。", "replyDate": 1796982664000}},
    ])
    monkeypatch.setattr(company, "_json", lookup)
    result = company.company_reply("002594", "2026-12-15", "甲乙基金")
    assert lookup.call_args_list[2].kwargs["keyWord"] == ""
    assert result["items"][0]["reply"] == "甲乙基金已实缴。"
    assert result["items"][0]["url"].endswith("1234567")
