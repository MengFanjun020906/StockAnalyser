"""Read-only company evidence for mainland China research questions."""
from __future__ import annotations

import math
import re
import time
from datetime import date, datetime, timedelta, timezone

import requests

from src.agent.tools.registry import ToolDefinition, ToolParameter

_IRM = "https://irm.cninfo.com.cn/newircs/"
_EM = "https://emweb.securities.eastmoney.com/PC_HSF10/BusinessAnalysis/"
_TYPES = {"产品": ("P", "2"), "地区": ("D", "3"), "行业": ("I", "1")}


def _json(url, *, post=None, deadline=None, **params):
    remaining = deadline - time.monotonic() if deadline is not None else 15
    if remaining < 1:
        raise requests.Timeout
    response = requests.request("POST" if post is not None else "GET", url, params=params, data=post,
                                timeout=(min(6, remaining / 2), min(9, remaining / 2)), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError("来源暂不可用")
    return response.json()


def _date(millis):
    return datetime.fromtimestamp(int(millis) / 1000, timezone(timedelta(hours=8))).date().isoformat()


def company_reply(stock_code, as_of, keyword=""):
    """Investor questions are search hints only. Return dated company replies."""
    code = str(stock_code)
    term = str(keyword or "").strip().casefold()
    if not re.fullmatch(r"[03]\d{5}", code) or len(term) > 40:
        return dict(status="invalid", error="限深市六位证券代码，关键词最多40字")
    items = []
    deadline = time.monotonic() + 24
    try:
        matches = _json(_IRM + "index/queryKeyboardInfo", post={"keyWord": code}, deadline=deadline)["data"]
        org = next(row["secid"] for row in matches if row.get("stockCode") == code)

        def matching_rows(query):
            rows = _json(_IRM + "company/question", post={}, deadline=deadline, stockcode=code, orgId=org,
                         pageSize=30, pageNum=1, keyWord=query)["rows"]
            return [row for row in rows if row.get("stockCode") == code and row.get("attachedContent")
                    and re.fullmatch(r"\d{6,24}", str(row.get("indexId")))
                    and term in (str(row.get("mainContent")) + str(row["attachedContent"])).casefold()]

        # Keyword search may omit answers containing the term only in the issuer response.
        rows = matching_rows(term)
        if term and not rows:
            rows = matching_rows("")
        seen = set()
        for row in rows:
            ident = str(row["indexId"])
            if ident in seen:
                continue
            seen.add(ident)
            detail = _json(_IRM + "question/getQuestionDetail", questionId=ident, deadline=deadline)["data"]
            if detail.get("stockCode") == code and detail.get("replyContent") and detail.get("replyDate"):
                day = _date(detail["replyDate"])
                if day <= as_of and term in (str(detail.get("questionContent")) + str(detail["replyContent"])).casefold():
                    items.append(dict(stock_code=code, source="深交所互动易", date=day,
                                      title=f"{code} 公司回复", reply=str(detail["replyContent"])[:1200],
                                      truncated=len(str(detail["replyContent"])) > 1200,
                                      url=f"https://irm.cninfo.com.cn/ircs/question/questionDetail?questionId={ident}"))
            if len(seen) >= 2:
                break
    except (requests.RequestException, KeyError, ValueError, TypeError, StopIteration, OverflowError, OSError):
        if not items:
            return dict(status="unavailable", error="互动易回复或时间暂不可核对")
        return dict(status="partial", items=items, gaps=["部分详情未能读取"])
    if not items:
        return dict(status="empty", error="本页未查到可核实的公司回复，不能据此否认关系")
    return dict(status="partial" if any(x["truncated"] for x in items) else "ok", items=items,
                basis="关键词未命中时补查最新回复首屏，最多核对两条详情。关键词可能只在提问中出现，以公司回复为准。")


def _segments(source, code, period, dimension):
    from src.agent.tools.data_tools import _to_tushare_ts_code

    symbol = _to_tushare_ts_code(code)
    kind, category = _TYPES[dimension]
    if source == "tushare:fina_mainbz":
        from data_provider.tushare_client import build_tushare_http_client

        df = build_tushare_http_client(timeout=6).query("fina_mainbz", ts_code=symbol, period=period, type=kind)
        for row in df.to_dict(orient="records"):
            if (row.get("ts_code") == symbol and str(row.get("end_date")) == period
                    and row.get("curr_type") == "CNY"):
                yield row.get("bz_item"), row.get("bz_sales")
    else:
        # Same fields as AKShare stock_zygc_em. Apply a bounded timeout before parsing.
        rows = _json(_EM + "PageAjax", code=symbol[-2:] + code)["zygcfx"]
        for row in rows:
            if (row.get("SECURITY_CODE") == code and str(row.get("MAINOP_TYPE")) == category
                    and str(row.get("REPORT_DATE"))[:10].replace("-", "") == period):
                yield row.get("ITEM_NAME"), row.get("MAIN_BUSINESS_INCOME")


def segments(stock_code, period, as_of, dimension="产品"):
    code = str(stock_code)
    try:
        day = date.fromisoformat(str(period))
        if (not re.fullmatch(r"[036]\d{5}", code) or day.isoformat() > as_of
                or dimension not in _TYPES or day.strftime("%m%d") not in ("0331", "0630", "0930", "1231")):
            raise ValueError
    except (TypeError, ValueError):
        return dict(status="invalid", error="需要沪深A股六位代码、报告期末日期和产品、地区或行业分类")
    chain = []
    for source in ("tushare:fina_mainbz", "东财主营构成"):
        values = {}
        incomplete = False
        try:
            for label, amount in _segments(source, code, day.strftime("%Y%m%d"), dimension):
                try:
                    value = float(amount)
                except (ValueError, TypeError):
                    incomplete = True
                    continue
                if not label or not math.isfinite(value) or label in values:
                    incomplete = True
                    continue
                values[label] = value
        except Exception as exc:
            state = "timeout" if isinstance(exc, (TimeoutError, requests.Timeout)) else "failed"
            if re.search("权限|积分|403|401", str(exc)):
                state = "denied"
            chain.append(dict(provider=source, result=state))
            continue
        if not values:
            chain.append(dict(provider=source, result="empty"))
            continue
        items = [dict(segment=k, revenue_cny=v) for k, v in sorted(values.items(), key=lambda x: -x[1])]
        status = "partial" if incomplete or len(items) > 30 else "ok"
        chain.append(dict(provider=source, result=status))
        return dict(status=status, source=source, source_chain=chain, stock_code=code, period=day.isoformat(),
                    dimension=dimension, items=items[:30], total_rows=len(items),
                    basis="同一报告期、同一分类，人民币元。可能含合计和抵销，不能直接求和或推断具体客户。")
    return dict(status="unavailable", source_chain=chain, error="两处来源均未取得该报告期同口径的主营构成")


def company_tools(as_of):
    return (
        ToolDefinition("research_company_reply", "检索深交所互动易，核对公司回复和回复日期，不以提问为事实。",
                       [ToolParameter("stock_code", "string", "深市六位代码"),
                        ToolParameter("keyword", "string", "可选关键词", required=False)],
                       lambda stock_code, keyword="": company_reply(stock_code, as_of, keyword)),
        ToolDefinition("research_segments", "沪深A股指定报告期主营收入构成，首选财务数据，缺失时查东财。",
                       [ToolParameter("stock_code", "string", "沪深六位代码"),
                        ToolParameter("period", "string", "报告期末 YYYY-MM-DD"),
                        ToolParameter("dimension", "string", "产品、地区或行业", required=False)],
                       lambda stock_code, period, dimension="产品": segments(stock_code, period, as_of, dimension)),
    )
