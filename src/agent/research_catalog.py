"""Read-only research capabilities. Never register tools in the shared executor here."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    label: str
    pattern: str
    tools: tuple[str, ...]


@dataclass(frozen=True)
class Record:
    """One issuer-level dataset shared by routing, tool selection and evidence checks."""
    pattern: str
    label: str
    tool: str
    date: str
    values: tuple[str, ...]


RECORDS = (
    Record("回购", "股份回购", "get_tushare_repurchase", "ann_date", ("amount", "vol")),
    Record("分红|派息|派现", "分红方案", "get_tushare_dividend", "ann_date", ("cash_div_tax", "cash_div", "stk_div")),
    Record("解禁|限售股上市", "限售股解禁", "get_tushare_share_float", "ann_date", ("float_share", "float_ratio")),
    Record("质押", "股权质押", "get_tushare_pledge_stat", "end_date", ("pledge_count", "pledge_ratio")),
    Record("增持|减持", "股东持股变动", "get_tushare_holder_trade", "ann_date", ("change_vol", "change_ratio")),
    Record("业绩预告|预增|预亏", "业绩预告", "get_tushare_forecast", "ann_date",
           ("p_change_min", "p_change_max", "net_profit_min", "net_profit_max")),
    Record("业绩快报", "业绩快报", "get_tushare_express", "ann_date", ("revenue", "n_income", "total_profit")),
    Record("融资余额|融券余额|融资买入|两融", "融资融券", "get_tushare_margin_detail", "trade_date",
           ("financing_balance", "short_balance", "financing_buy", "margin_balance")),
    Record("大宗交易", "大宗交易", "get_tushare_block_trade", "trade_date", ("price", "amount", "volume")),
    Record("龙虎榜", "龙虎榜", "get_tushare_dragon_tiger_list", "trade_date", ("net_inflow", "amount")),
    Record("龙虎榜", "龙虎榜席位", "get_tushare_dragon_tiger_inst", "trade_date", ("net_inflow",)),
)
RECORD_TOOLS = {r.tool: r for r in RECORDS}


def requested_records(question):
    seats = bool(re.search("机构|席位|营业部|游资", question))
    return [r for r in RECORDS if re.search(r.pattern, question)
            and r.tool != ("get_tushare_dragon_tiger_list" if seats else "get_tushare_dragon_tiger_inst")]


# Tool availability is resolved against the current executor, not an installed SDK.
CATALOG = (
    Capability("公开资料", "", ("research_news", "get_market_indices", "get_cls_telegraph_news")),
    Capability("行情统计", "行情|统计|价格|股价|交易日|涨|跌|收益|胜率|收盘|走势|表现|指数|回撤|相关性|波动|复盘", (
        "get_realtime_quote", "get_daily_history", "get_tushare_index_daily",
        "get_tushare_trade_calendar", "research_returns")),
    Capability("公司经营", "公司|比较|对比|相比|区别|盈利|财[报务]|营收|利润|现金流|资产|负债|估值|市盈率|市净率|毛利|业绩|分红|主营|分产品|分行业|分地区|(?i:roe|eps|vs)", (
        "get_stock_business_context", "get_tushare_financial_indicators", "get_tushare_daily_basic",
        "get_tushare_financial_statements", "research_segments")),
    Capability("主题关联", "概念|产业链|受益|关联|供应链|供应商|供货|合作|订单|签约|参股|持股关系|利[好空]哪些|影响哪些|成[份分]股|题材", (
        "research_theme_members", "get_tushare_ths_member", "get_stockapi_sector_constituents",
        "get_stock_business_context", "research_segments")),
    Capability("公司披露", "互动易|董秘|持有|股权|持股|公司回复|公告|披露|原文|澄清|传闻|证实|回购|解禁|质押|分红|业绩|增持|减持|股东|异动|上市|重组|财报|调研|股息|限售", (
        "get_tushare_announcements", "get_stock_disclosure_events", "research_disclosure", "research_company_reply")),
    Capability("业绩事件", "业绩|快报|预告|预增|预亏|财报", ("get_tushare_forecast", "get_tushare_express")),
    Capability("股东事件", "回购|解禁|质押|分红|派息|派现|增持|减持|股东|限售|股息", (
        "get_tushare_repurchase", "get_tushare_share_float", "get_tushare_holder_trade",
        "get_tushare_pledge_stat", "get_tushare_dividend")),
    Capability("行业板块", "板块|行业|领涨|领跌|复盘|轮动", ("get_sector_rankings", "get_tushare_trade_calendar")),
    Capability("资金流向", "资金|主力|流入|流出|净买|净卖|北[向上]|南[向下]|沪股通|深股通", (
        "get_market_capital_flow", "get_board_capital_flow", "get_capital_flow",
        "get_northbound_capital_flow", "get_stockapi_sector_flow_history", "get_stockapi_hot_sectors")),
    Capability("交易异动", "异动|龙虎榜|游资|融资|融券|两融|大宗交易|涨停|跌停|席位", (
        "get_tushare_dragon_tiger_list", "get_tushare_dragon_tiger_inst", "get_tushare_margin_detail",
        "get_tushare_block_trade", "get_tushare_limit_list_d")),
    Capability("宏观事件", "宏观|政策|人民币|汇率|利率|通胀|降息|加息|央行|经济|关税|(?i:pmi|cpi|gdp|ppi)", (
        "get_macro_finance_news", "get_tushare_index_daily")),
)


def capabilities(question: str) -> list[str]:
    labels = [c.label for c in CATALOG if re.search(c.pattern, question)]
    if "主题关联" in labels and "公司披露" not in labels:
        labels.append("公司披露")
    # Vague follow-ups still need a small general-purpose data set.
    if len(labels) == 1:
        labels.extend(["行情统计", "公司经营", "公司披露", "宏观事件"])
    return labels


def allowed_tools(spec: dict) -> set[str]:
    if spec.get("quick"):
        return set()
    labels = spec.get("capabilities")
    return {name for c in CATALOG if labels is None or c.label in labels for name in c.tools}


def evidence_status(payload):
    """Classify provider metadata, never mistake numeric zero for missing data."""
    if not isinstance(payload, dict):
        return "empty" if payload is None or payload == [] or payload == "" else "ok"
    status = str(payload.get("status") or "").lower()
    if payload.get("timeout") or status == "timeout":
        return "timeout"
    if status in {"empty", "unavailable", "not_supported", "denied", "ambiguous", "stale", "invalid"}:
        return status
    if (payload.get("error") or payload.get("success") is False
            or status in {"failed", "error", "failure", "forbidden", "unauthorized"}):
        return "failed"
    series = [payload[k] for k in ("items", "data", "top_sectors", "bottom_sectors") if k in payload]
    if not (set(payload) - {"status", "success", "source", "source_chain", "api_name"}):
        return "empty"
    if series and all(x is None or x == [] or x == {} or x == "" for x in series):
        return "empty"
    if payload.get("errors") and not series and set(payload) <= {"errors", "source_chain", "status", "api_name"}:
        return "failed"
    return "partial" if status == "partial" or payload.get("degraded") else "ok"


def evidence_summary(call):
    """Record only safe metadata. Never copy request parameters or gateway errors."""
    if "research_evidence" in call:
        return call["research_evidence"]
    data = call.get("result_json")
    status = evidence_status(data)
    if call.get("timeout"):
        status = "timeout"
    elif not call.get("success") and status in ("ok", "partial", "empty"):
        status = "failed"
    payload = data if isinstance(data, dict) else {}
    sources = []
    if isinstance(payload.get("items"), list):
        for row in payload["items"][:10]:
            provider = row.get("source") if isinstance(row, dict) else None
            if isinstance(provider, str) and re.fullmatch(r"[\w.+:-]{1,80}", provider):
                sources.append(provider)
    chain = payload.get("source_chain")
    for item in chain if isinstance(chain, list) else []:
        provider = item.get("provider") if isinstance(item, dict) else None
        if isinstance(provider, str) and re.fullmatch(r"[\w.+:-]{1,80}", provider):
            sources.append(provider)
    for key in ("source", "data_source", "fallback_source"):
        provider = payload.get(key)
        if isinstance(provider, str) and re.fullmatch(r"[\w.+:-]{1,80}", provider):
            sources.append(provider)
    return dict(tool=call["tool"], status=status, sources=list(dict.fromkeys(sources)))


def summarize_result(call, text):
    """Classify the original response before tracing/model compaction removes diagnostics."""
    try:
        payload = json.loads(text)
    except (ValueError, TypeError):
        payload = text
    summary = evidence_summary(dict(call, result_json=payload))
    if not isinstance(payload, dict) or call["tool"].startswith("research_"):
        return summary
    # Prefer returned rows. A top-level stock_code on a table often echoes the request.
    blocks = payload.get("blocks")
    tables = list(blocks.values()) if isinstance(blocks, dict) else [payload]
    codes = set()
    for table in tables:
        if not isinstance(table, dict) or evidence_status(table) not in {"ok", "partial"}:
            continue
        rows = table.get("items", [table])
        for row in rows[:50] if isinstance(rows, list) else []:
            if not isinstance(row, dict):
                continue
            code = str(row.get("ts_code") or row.get("code") or row.get("stock_code") or "").split(".")[0]
            if re.fullmatch("[03468][0-9]{5}", code):
                codes.add(code)
    if codes:
        summary["issuers"] = sorted(codes)
    return summary
