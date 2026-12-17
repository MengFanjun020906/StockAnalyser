"""Close-to-close statistics for research. Never substitute a stock with the same digits as an index."""
from __future__ import annotations

import math
import re
from datetime import date, timedelta
from statistics import stdev


def index_window(question, now):
    """Bind a single named mainland index and a calendar period before tool selection."""
    period = re.search("本周|这周|上周|本月|这个月|上月|上个月", question)
    if not period or not re.search("回撤|波动率|涨跌幅|涨幅|收益率|上涨天数", question):
        return None
    if re.search(r"交易日|20\d\d年|(?<!\d)\d{6}(?!\d)", question):
        return None
    from data_provider.tickflow_fetcher import _CN_MAIN_INDEX_QUOTES
    matches = [(code, name) for code, _, name in _CN_MAIN_INDEX_QUOTES if name in question]
    if len(matches) != 1 or len(re.findall(period.re, question)) != 1:
        return None
    code, name = matches[0]
    today = now.date()
    end = today if now.hour >= 15 else today - timedelta(days=1)
    if "周" in period[0]:
        start = today - timedelta(days=today.weekday())
        if period[0].startswith("上"):
            start, end = start - timedelta(days=7), start - timedelta(days=1)
    else:
        start = today.replace(day=1)
        if period[0].startswith("上"):
            end = start - timedelta(days=1)
            start = end.replace(day=1)
    return dict(code=code, name=name, start=start.isoformat(), end=end.isoformat())


def _date(value):
    stamp = str(value or "")[:10]
    if re.fullmatch(r"\d{8}", stamp):
        stamp = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
    return date.fromisoformat(stamp)


def index_returns(registry, window):
    """Require a full calendar and the preceding session, even across holidays."""
    start, end = _date(window["start"]), _date(window["end"])
    if start > end:
        return {"error": "所选区间还没有完整交易日"}
    code = window["code"]
    params = dict(start_date=start.strftime("%Y%m%d"), end_date=end.strftime("%Y%m%d"), limit=40)
    calendar = registry.execute("get_tushare_trade_calendar", exchange="SZSE" if code.endswith(".SZ") else "SSE", **params)
    if not isinstance(calendar, dict) or calendar.get("status") != "ok":
        return {"error": "未取得交易日历"}
    try:
        days = {}
        for row in calendar["items"]:
            day = _date(row["cal_date"])
            if day in days or row["is_open"] not in (0, 1, "0", "1"):
                raise ValueError
            days[day] = row
        expected = {start + timedelta(days=i) for i in range((end - start).days + 1)}
        if set(days) != expected:
            raise ValueError
        sessions = sorted(day for day, row in days.items() if int(row["is_open"]))
        if not sessions:
            return {"error": "所选区间没有完整交易日"}
        base = _date(days[sessions[0]]["pretrade_date"])
        if base >= start:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        return {"error": "交易日历不完整，无法核对区间起点"}
    params["start_date"] = base.strftime("%Y%m%d")
    prices = registry.execute("get_tushare_index_daily", index_code=code, **params)
    if not isinstance(prices, dict) or prices.get("status") != "ok":
        return {"error": "未取得指数日线"}
    try:
        rows = {}
        for item in prices["items"]:
            day = _date(item["trade_date"])
            if item["ts_code"] != code or day in rows or isinstance(item["close"], bool):
                raise ValueError
            rows[day] = float(item["close"])
        if sorted(rows) != [base, *sessions]:
            raise ValueError
        data = close_stats([dict(date=day.isoformat(), close=rows[day]) for day in sorted(rows)])
        return dict(data, source="指数日线与交易日历", code=code, index_window=window)
    except (KeyError, TypeError, ValueError, OverflowError):
        return {"error": "指数代码、收盘点位或交易日期与指定区间不符"}


def close_stats(rows):
    """Recompute from the complete path, including the session before the first return."""
    if len(rows) < 2:
        raise ValueError("缺少基准收盘价")
    dates = [_date(row["date"]) for row in rows]
    values = [row["close"] for row in rows]
    if dates != sorted(set(dates)) or any(isinstance(v, bool) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("日期或收盘价无效")
    moves = [b / a - 1 for a, b in zip(values, values[1:])]
    if not all(math.isfinite(r * 100) for r in moves) or not math.isfinite(values[-1] / values[0] * 100):
        raise ValueError("价格序列无法生成有效收益率")
    peak = 0
    worst = 0.0
    peak_date = trough_date = None
    for i, value in enumerate(values):
        if value > values[peak]:
            peak = i
        drop = value / values[peak] - 1
        if drop < worst:
            worst, peak_date, trough_date = drop, dates[peak].isoformat(), dates[i].isoformat()
    up = sum(x > 0 for x in moves)
    sigma = stdev(moves) if len(moves) > 1 else None
    return dict(start=dates[0].isoformat(), end=dates[-1].isoformat(), periods=len(moves), closes=rows,
                up_days=up, down_days=sum(x < 0 for x in moves), flat_days=sum(x == 0 for x in moves),
                up_pct=round(100 * up / len(moves), 2), return_pct=round(100 * (values[-1] / values[0] - 1), 2),
                max_drawdown_pct=round(100 * worst, 2), peak_date=peak_date, trough_date=trough_date,
                daily_volatility_pct=round(100 * sigma, 2) if sigma is not None else None,
                annual_volatility_pct=round(100 * sigma * math.sqrt(252), 2) if sigma is not None else None,
                basis="按相邻有效收盘价计算，回撤从此前最高收盘价计算，日收益率样本标准差按252个交易日年化")


def verified_path(data):
    try:
        expected = close_stats(data["closes"])
        return all(key in data and data[key] == value for key, value in expected.items() if key != "basis")
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
