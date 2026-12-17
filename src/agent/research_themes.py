"""Resolve an A-share theme by name. A theme label alone never proves a relationship."""
from __future__ import annotations

import re
import time
from datetime import date
from threading import Lock

from src.agent.tools.registry import ToolDefinition, ToolParameter


def _fetch(api, *, timeout=10, **params):
    from data_provider.tushare_client import build_tushare_http_client

    client = build_tushare_http_client(timeout=timeout)
    return client.query(api, **params).to_dict(orient="records")


def _key(name):
    return re.sub(r"\s+|概念股?$", "", str(name).strip()).casefold()


def _load(provider, name, day, chain, fetch):
    """One catalogue request and at most one member request per provider."""
    dc = provider == "dc"
    params = dict(trade_date=day, idx_type="概念板块") if dc else dict(exchange="A", type="N")
    entry = dict(provider=f"tushare:{provider}_index", basis=day if dc else "最新快照")
    chain.append(entry)
    try:
        rows = fetch(provider + "_index", **params)
        matches = {str(r.get("ts_code")): r for r in rows
                   if _key(r.get("name", "")) == name and r.get("ts_code")}
        if dc:
            matches = {k: r for k, r in matches.items() if str(r.get("trade_date")) == day}
        if len(matches) != 1:
            entry["result"] = "ambiguous" if matches else "empty"
            return {}
        code, board = next(iter(matches.items()))
        entry.update(result="ok", board=code, name=board["name"])
        entry = dict(provider=f"tushare:{provider}_member", board=code, basis=day if dc else "最新快照")
        chain.append(entry)
        rows = fetch(provider + "_member", ts_code=code, **({"trade_date": day} if dc else {}))
        members = {}
        for row in rows:
            if row.get("ts_code") != code or (dc and str(row.get("trade_date")) != day):
                continue
            symbol = str(row.get("con_code", "")).upper()
            if re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", symbol):
                members[symbol] = str(row.get("name" if dc else "con_name") or symbol)
        entry.update(result="ok" if members else "empty", rows=len(rows), unique=len(members))
        if members and (len(members) != len(rows) or (dc and len(rows) >= 8000)
                        or (not dc and board.get("count") is not None
                            and str(board["count"]) != str(len(members)))):
            entry.update(result="partial", warning="目录数量不一致、行有重复或缺失，或达到单次上限")
        return members
    except Exception as exc:
        entry["result"] = _failure(exc)
        return {}


def _failure(exc):
    message = str(exc).lower()
    if re.search("权限|积分|无权|403|401|permission|denied", message):
        return "denied"
    if isinstance(exc, TimeoutError) or re.search("timeout|timed out|超时", message):
        return "timeout"
    return "failed"


def theme_members(name, as_of, trade_date="", offset=0, limit=20, *, fetch=None, candidate_index=None):
    key = _key(name or "")
    try:
        day = date.fromisoformat(trade_date or as_of)
        if (not key or len(key) > 60 or day > date.fromisoformat(as_of)
                or type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= 50):
            raise ValueError
    except (ValueError, TypeError):
        return dict(status="invalid", error="请提供有效概念名称、非未来日期、非负偏移和1至50的条数")
    chain = []
    day_key = day.strftime("%Y%m%d")
    dc = _load("dc", key, day_key, chain, fetch or _fetch)
    # A current THS snapshot must never be substituted for explicit dated membership.
    ths = {} if trade_date else _load("ths", key, day_key, chain, fetch or _fetch)
    common = dc.keys() & ths.keys()
    codes = sorted(dc.keys() | ths.keys(), key=lambda code: (code not in common, code))
    meta = dict(source_chain=chain, total_rows=len(codes), dc_count=len(dc), trade_date=day.isoformat(),
                ths_count=None if trade_date else len(ths), overlap=None if not (dc and ths) else len(common),
                basis=("东财指定交易日" if trade_date else "东财研究日与同花顺最新快照，日期可能不同")
                + "。按两方均收录优先、证券代码排序，仅作查证线索，不能证明股权、合作或受益。")
    if not codes or offset >= len(codes):
        reasons = {"denied": "无接口权限", "timeout": "查询超时", "ambiguous": "板块重名",
                   "failed": "查询失败", "empty": "无匹配数据", "ok": "已获取", "partial": "部分数据"}
        status = next((k for k in reasons if any(e["result"] == k for e in chain)), "empty")
        detail = "、".join(f"{e['provider']} {reasons[e['result']]}" for e in chain)
        return dict(status="empty" if codes else status,
                    error="偏移超出名单范围" if codes else "无法核实名单，" + detail, items=[], **meta)
    if candidate_index is not None:
        candidate_index[key, day_key] = {**ths, **dc}
    items = [dict(code=c, name=dc.get(c) or ths[c],
                  sources=[k for k, rows in (("东财", dc), ("同花顺", ths)) if c in rows])
             for c in codes[offset:offset + limit]]
    next_offset = offset + len(items) if offset + len(items) < len(codes) else None
    return dict(status="partial" if any(e["result"] != "ok" for e in chain) else "ok",
                items=items, next_offset=next_offset, **meta)


def theme_tool(as_of, *, current=False, candidate_index=None):
    # Pin empty results and failures too. A source recovering mid-page would shift offsets.
    snapshots = {}
    lock = Lock()

    def resolve(theme, trade_date="", offset=0, limit=20):
        from src.agent.tools.data_tools import _get_agent_timeout_attr

        budget = _get_agent_timeout_attr("agent_tool_call_timeout_seconds", 30)
        per_request = _get_agent_timeout_attr("agent_tushare_tool_timeout_seconds", 20)
        deadline = time.monotonic() + max(1, budget - 1)

        def fetch(api, **params):
            key = (api, tuple(sorted(params.items())))
            if not lock.acquire(timeout=max(0, deadline - time.monotonic())):
                raise TimeoutError
            try:
                if key in snapshots:
                    rows, failure = snapshots[key]
                    if failure:
                        raise RuntimeError(failure)
                    return rows
                remaining = int(deadline - time.monotonic())
                if remaining < 1:
                    raise TimeoutError
                if len(snapshots) >= 24:
                    raise RuntimeError("theme lookup limit")
                try:
                    rows = _fetch(api, timeout=min(remaining, max(1, int(per_request)), 10), **params)
                except Exception as exc:
                    snapshots[key] = (None, _failure(exc))
                    raise
                snapshots[key] = (rows, None)
                return rows
            finally:
                lock.release()

        # A model-supplied date must not disable the latest snapshot for undated queries.
        return theme_members(theme, as_of, "" if current else trade_date, offset, limit, fetch=fetch,
                             candidate_index=candidate_index)

    return ToolDefinition(
        "research_theme_members",
        ("按概念名称查最新A股成分，分别返回东财当日及同花顺最新快照，不代表受益排名。" if current else
         "按概念名称查A股成分，名称不含上市等事件词。历史问题必须指定交易日，仅查东财。名单不是受益排名。"),
        [ToolParameter("theme", "string", "准确概念名称"),
         *([] if current else [ToolParameter("trade_date", "string", "指定交易日 YYYY-MM-DD", required=False)]),
         ToolParameter("offset", "integer", "下页起点，默认0", required=False),
         ToolParameter("limit", "integer", "每页1至50条，默认20", required=False)],
        resolve)
