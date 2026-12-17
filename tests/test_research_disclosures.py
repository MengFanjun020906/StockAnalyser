"""Offline proof of issuer, date and page binding for financial research."""
from datetime import date

import pytest

from src.agent import research_disclosures as rd
from src.agent.tools.registry import ToolDefinition, ToolRegistry
from src.agent.trace_research import _check, _disclosure_notes, _registry, plan

DAY = "2025-02-11"
CODE = "688158"
LINK = "https://static.cninfo.com.cn/finalpage/2025-02-11/1222502508.PDF"
DETAIL = ("http://www.cninfo.com.cn/new/disclosure/detail?"
          "stockCode=688158&announcementId=1222502508&orgId=demo&announcementTime=2025-02-11")
ROW = dict(title="测试公告", ann_date="20250211 00:00:00", ts_code=CODE, url=DETAIL)
PAGES = ["证券代码：688158\n公司进行了模型适配。公司未直接或间接持有深度",
         "求索（DeepSeek）的股权，未开展业务合作。"]


def registry(first, second=None):
    tools = ToolRegistry()
    tools.register(ToolDefinition("get_tushare_announcements", "公告列表", [], first))
    if second:
        tools.register(ToolDefinition("get_stock_disclosure_events", "披露", [], second))
    return _registry(tools, plan("查询公告原文"))


def query(tools, **kwargs):
    return tools.execute("research_disclosure", stock_code=CODE, ann_date=DAY, keyword="deepSeek", **kwargs)


@pytest.mark.parametrize("url", [
    "https://localhost/a.pdf", LINK.replace("cninfo.com.cn", "cninfo.com.cn.bad"),
    LINK.replace("2025", "2024"), DETAIL.replace("688158", "123456"),
    DETAIL.replace("1222502508", "12/34"), LINK.replace("https", "file"),
])
def test_rejects_unrelated_urls(url):
    assert rd._archive_url(dict(ROW, url=url), CODE, date.fromisoformat(DAY)) is None


def test_matched_issuer_date_cross_page_denial_and_fallback(monkeypatch):
    def pages(url):
        assert url == LINK
        return PAGES

    def fallback(**kw):
        assert kw["start_date"] == kw["end_date"] == "20250211"
        return {"items": [ROW]}

    monkeypatch.setattr(rd, "_pages", pages)
    result = query(registry(lambda **_: {"items": [dict(ROW, ts_code="000001")]}, fallback))
    assert result["status"] == "ok" and len(result["source_chain"]) == 2
    row = result["items"][0]
    assert row["page"] == 1 and row["end_page"] == 2 and row["check_negation"]
    calls = [dict(tool="research_disclosure", success=True, result_json=result)]
    note = _disclosure_notes(calls)
    assert "第1–2页" in note and "未直接或间接持有" in note and LINK + "#page=1" in note


@pytest.mark.parametrize("pages", [[""], ["证券代码：600519 DeepSeek"], ["证券代码：688158 缺失"]])
def test_missing_pages_keyword_or_wrong_issuer(monkeypatch, pages):
    monkeypatch.setattr(rd, "_pages", lambda _: pages)
    assert query(registry(lambda **_: {"items": [ROW]}))["status"] == "empty"


def test_no_title_only_proof():
    calls = [dict(tool="get_tushare_announcements", success=True, result_json={"items": [ROW]})]
    assert any("公告正文" in s for s in _check("已确认", calls, plan("核对公告原文"), []))


def test_parser_missing(monkeypatch):
    def missing(_):
        raise FileNotFoundError()

    monkeypatch.setattr(rd, "_pages", missing)
    result = query(registry(lambda **_: {"items": [ROW]}))
    assert not result["items"] and "未安装" in result["error"]


def test_download_limits(monkeypatch):
    from unittest.mock import MagicMock
    response = MagicMock(status_code=200)
    response.__enter__.return_value = response
    response.iter_content.return_value = [b"%PDF-1.7"]
    monkeypatch.setattr(rd, "_MAX_BYTES", 6)
    monkeypatch.setattr(rd.requests, "get", lambda *a, **kw: response)
    with pytest.raises(ValueError, match="超限"):
        rd._pages(LINK)
