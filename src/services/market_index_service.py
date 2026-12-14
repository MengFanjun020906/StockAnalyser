# -*- coding: utf-8 -*-
"""Read-only CN index dashboard data (realtime snapshot + daily + intraday).

Display only.  This module never writes to the database and never feeds the
trading engine.  Every upstream call degrades to an empty payload instead of
raising, so the dashboard keeps rendering when one data source is down.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.core.trading_calendar import (
    get_effective_trading_date,
    get_market_now,
    is_market_open,
)

logger = logging.getLogger(__name__)

DASHBOARD_INDEXES: Tuple[Dict[str, str], ...] = (
    {"code": "sh000001", "symbol": "000001", "name": "上证指数"},
    {"code": "sz399001", "symbol": "399001", "name": "深证成指"},
    {"code": "sz399006", "symbol": "399006", "name": "创业板指"},
)

REALTIME_TTL_SECONDS = 20.0
INTRADAY_TTL_SECONDS = 45.0
DAILY_TTL_SECONDS = 600.0
DAILY_WINDOW_DAYS = 180
FETCH_TIMEOUT_SECONDS = 12.0
REALTIME_REQUEST_TIMEOUT_SECONDS = 5.0
SINA_INDEX_URL = "https://hq.sinajs.cn/list={codes}"
TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q={codes}"
TENCENT_MINUTE_URL = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code={code}"
SINA_MINLINE_URL = (
    "https://quotes.sina.cn/cn/api/openapi.php/CN_MinlineService.getMinlineData?symbol={code}"
)
TENCENT_KLINE_URL = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{count},qfq"
)

_CACHE: Dict[str, Tuple[float, Any]] = {}
_CACHE_LOCK = threading.Lock()

_FAILED_UNTIL: Dict[str, float] = {}
FAILED_COOLDOWN_SECONDS = 30.0


# ---------------------------------------------------------------------------
# market clock
# ---------------------------------------------------------------------------
def _is_trading_day(day: date) -> bool:
    """Weekday guard plus the shared trading calendar (fail-open on holidays)."""

    return day.weekday() < 5 and is_market_open("cn", day)


def market_phase(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Return the current A-share session phase in Asia/Shanghai time."""

    moment = get_market_now("cn", current_time=now)
    day = moment.date()
    trading_day = _is_trading_day(day)
    minutes = moment.hour * 60 + moment.minute

    if not trading_day:
        phase, label = "closed", "休市"
    elif minutes < 9 * 60 + 30:
        phase, label = "pre_open", "未开盘"
    elif minutes <= 11 * 60 + 30:
        phase, label = "open", "交易中"
    elif minutes < 13 * 60:
        phase, label = "break", "午间休市"
    elif minutes < 15 * 60:
        phase, label = "open", "交易中"
    else:
        phase, label = "closed", "已收盘"

    return {
        "phase": phase,
        "label": label,
        "is_trading_day": trading_day,
        "is_live": phase in {"open", "break"},
        "as_of": moment.isoformat(timespec="seconds"),
    }


def _session_date(now: Optional[datetime] = None) -> date:
    """Minute bars belong to today while the session is live, else the last session."""

    moment = get_market_now("cn", current_time=now)
    minutes = moment.hour * 60 + moment.minute
    if _is_trading_day(moment.date()) and minutes >= 9 * 60 + 30:
        return moment.date()
    return get_effective_trading_date("cn", current_time=moment)


# ---------------------------------------------------------------------------
# cache plumbing
# ---------------------------------------------------------------------------
def _cache_lookup(key: str, ttl: float) -> Tuple[Any, bool]:
    """Return ``(value, fresh)`` for one cache key."""

    with _CACHE_LOCK:
        hit = _CACHE.get(key)
    if hit is None:
        return None, False
    return hit[1], (time.monotonic() - hit[0] < ttl)


def _cache_store(key: str, value: Any) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), value)


def _can_fetch(key: str) -> bool:
    with _CACHE_LOCK:
        return _FAILED_UNTIL.get(key, 0.0) <= time.monotonic()


def _mark_failed(key: str) -> None:
    with _CACHE_LOCK:
        _FAILED_UNTIL[key] = time.monotonic() + FAILED_COOLDOWN_SECONDS


def _parallel_fetch(
    tasks: List[Tuple[str, Callable[[], Any]]], timeout: float
) -> Dict[str, Tuple[str, Any]]:
    """Fetch several upstream sources concurrently; missing keys mean timeout."""

    results: Dict[str, Tuple[str, Any]] = {}
    results_lock = threading.Lock()

    def _run(key: str, loader: Callable[[], Any]) -> None:
        try:
            outcome: Tuple[str, Any] = ("ok", loader())
        except BaseException as exc:  # noqa: BLE001 - surfaced as a degraded field
            outcome = ("error", exc)
        with results_lock:
            results[key] = outcome

    threads = []
    for key, loader in tasks:
        thread = threading.Thread(target=_run, args=(key, loader), daemon=True)
        thread.start()
        threads.append(thread)

    deadline = time.monotonic() + timeout
    for thread in threads:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        thread.join(remaining)

    with results_lock:
        return dict(results)


# ---------------------------------------------------------------------------
# upstream fetchers
# ---------------------------------------------------------------------------
def _safe_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _fetch_realtime() -> List[Dict[str, Any]]:
    """Three-index snapshot: Sina first, Tencent as a bounded fallback."""

    try:
        rows = _fetch_realtime_sina()
    except Exception as exc:  # noqa: BLE001 - fall back to tencent
        logger.info("[IndexDashboard] 新浪实时失败: %s，尝试腾讯实时", exc)
        rows = []
    if rows:
        return rows
    return _fetch_realtime_tencent()


def _fetch_realtime_sina() -> List[Dict[str, Any]]:
    """Three-index snapshot from Sina; one bounded HTTP call for all indices."""

    import requests

    codes = ",".join(meta["code"] for meta in DASHBOARD_INDEXES)
    response = requests.get(
        SINA_INDEX_URL.format(codes=codes),
        headers={"Referer": "https://finance.sina.com.cn"},
        timeout=REALTIME_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    response.encoding = "gbk"

    by_code = {meta["code"]: meta for meta in DASHBOARD_INDEXES}
    rows: List[Dict[str, Any]] = []
    for line in (response.text or "").splitlines():
        if 'hq_str_' not in line or '="' not in line:
            continue
        head, payload = line.split('="', 1)
        code = head.rsplit("hq_str_", 1)[-1].strip()
        meta = by_code.get(code)
        fields = payload.rstrip('";').split(",")
        if meta is None or len(fields) < 10:
            continue

        current = _safe_float(fields[3])
        prev_close = _safe_float(fields[2])
        if current is None or prev_close is None or prev_close <= 0:
            continue
        change = current - prev_close
        high = _safe_float(fields[4]) or current
        low = _safe_float(fields[5]) or current
        rows.append(
            {
                "code": code,
                "name": meta["name"],
                "current": current,
                "change": round(change, 2),
                "change_pct": round(change / prev_close * 100.0, 2),
                "open": _safe_float(fields[1]),
                "high": high,
                "low": low,
                "prev_close": prev_close,
                "volume": _safe_float(fields[8]),
                "amount": _safe_float(fields[9]),
                "amplitude": round((high - low) / prev_close * 100.0, 2),
                "quote_time": f"{fields[30]} {fields[31]}".strip() if len(fields) > 31 else None,
            }
        )
    return rows


def _fetch_realtime_tencent() -> List[Dict[str, Any]]:
    """Tencent fallback: batch quote, one request for all three indices."""

    import requests

    codes = ",".join(meta["code"] for meta in DASHBOARD_INDEXES)
    response = requests.get(
        TENCENT_QUOTE_URL.format(codes=codes),
        timeout=REALTIME_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    response.encoding = "gbk"

    by_code = {meta["code"]: meta for meta in DASHBOARD_INDEXES}
    rows: List[Dict[str, Any]] = []
    for line in (response.text or "").splitlines():
        if "v_" not in line or "=" not in line:
            continue
        head, payload = line.split("=", 1)
        code = head.replace("v_", "").strip()
        meta = by_code.get(code)
        fields = payload.strip().strip('";').split("~")
        if meta is None or len(fields) < 35:
            continue

        current = _safe_float(fields[3])
        prev_close = _safe_float(fields[4])
        if current is None or prev_close is None or prev_close <= 0:
            continue
        high = _safe_float(fields[33]) or current
        low = _safe_float(fields[34]) or current
        volume = _safe_float(fields[36])
        amount_wan = _safe_float(fields[37])
        rows.append(
            {
                "code": code,
                "name": meta["name"],
                "current": current,
                "change": round(current - prev_close, 2),
                "change_pct": round((current - prev_close) / prev_close * 100.0, 2),
                "open": _safe_float(fields[5]),
                "high": high,
                "low": low,
                "prev_close": prev_close,
                "volume": volume * 100 if volume is not None else None,
                "amount": amount_wan * 10000 if amount_wan is not None else None,
                "amplitude": round((high - low) / prev_close * 100.0, 2),
                "quote_time": fields[30].strip() if len(fields) > 30 else None,
                "source": "tencent",
            }
        )
    return rows


def _fetch_index_daily(code: str, end: date) -> List[Dict[str, Any]]:
    """Daily bars with a three-stage fallback: Tencent → akshare → Tushare/cache.

    Tencent is bounded and usually reachable from the server; akshare (eastmoney)
    is the historical backup; the last resort is the local ``index_daily`` CSV
    cache plus a direct Tushare ``index_daily`` call when ``TUSHARE_TOKEN`` is
    configured, so a dashboard keeps rendering even when both HTTP vendors fail.
    """

    try:
        bars = _fetch_daily_tencent(code)
    except Exception as exc:  # noqa: BLE001 - fall back to akshare
        logger.info("[IndexDashboard] 腾讯日线失败 %s: %s，尝试 akshare", code, exc)
        bars = []
    if bars:
        return bars

    symbol = code[2:] if code[:2].isalpha() else code
    try:
        bars = _fetch_daily_akshare(symbol, end)
    except Exception as exc:  # noqa: BLE001 - fall back to tushare/cache
        logger.info("[IndexDashboard] akshare 日线失败 %s: %s，尝试 Tushare/本地缓存", symbol, exc)
        bars = []
    if bars:
        return bars

    try:
        bars = _fetch_daily_tushare(symbol, end)
    except Exception as exc:  # noqa: BLE001 - fall back to local cache
        logger.info("[IndexDashboard] Tushare 日线失败 %s: %s，尝试本地基准缓存", symbol, exc)
        bars = []
    if bars:
        return bars
    return _fetch_daily_benchmark_cache(symbol, end)


def _fetch_daily_tushare(symbol: str, end: date) -> List[Dict[str, Any]]:
    """Index daily bars straight from Tushare ``index_daily`` (needs a token)."""

    from src.backtest.factor_eval.data import normalize_benchmark_code
    from data_provider.tushare_client import query_tushare_api

    ts_code = normalize_benchmark_code(symbol)
    if ts_code is None:
        return []
    start = end - timedelta(days=DAILY_WINDOW_DAYS)
    df = query_tushare_api(
        "index_daily",
        {
            "ts_code": ts_code,
            "start_date": start.strftime("%Y%m%d"),
            "end_date": end.strftime("%Y%m%d"),
        },
        fields="trade_date,open,high,low,close,vol,amount",
        timeout=15,
    )
    if df is None or getattr(df, "empty", True):
        return []

    bars: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        raw_day = str(row.get("trade_date") or "").strip()
        close = _safe_float(row.get("close"))
        if len(raw_day) != 8 or close is None:
            continue
        bars.append(
            {
                "date": f"{raw_day[:4]}-{raw_day[4:6]}-{raw_day[6:]}",
                "open": _safe_float(row.get("open")),
                "close": close,
                "high": _safe_float(row.get("high")),
                "low": _safe_float(row.get("low")),
                "volume": _safe_float(row.get("vol")),
                "amount": _safe_float(row.get("amount")),
            }
        )
    bars.sort(key=lambda item: item["date"])
    return bars[-DAILY_WINDOW_DAYS:]


def _fetch_daily_benchmark_cache(symbol: str, end: date) -> List[Dict[str, Any]]:
    """Last resort: the local ``benchmark_*`` CSV cache written by factor eval."""

    from src.backtest.factor_eval.data import load_benchmark_series

    start = end - timedelta(days=DAILY_WINDOW_DAYS)
    series = load_benchmark_series(symbol, start, end)
    bars = [
        {
            "date": day.isoformat(),
            "open": bar.get("open"),
            "close": bar.get("close"),
            "high": None,
            "low": None,
            "volume": None,
            "amount": None,
        }
        for day, bar in sorted(series.bars.items())
        if bar.get("close")
    ]
    return bars[-DAILY_WINDOW_DAYS:]


def _fetch_daily_akshare(symbol: str, end: date) -> List[Dict[str, Any]]:
    import akshare as ak

    start = end - timedelta(days=DAILY_WINDOW_DAYS)
    df = ak.index_zh_a_hist(
        symbol=symbol,
        period="daily",
        start_date=start.strftime("%Y%m%d"),
        end_date=end.strftime("%Y%m%d"),
    )
    if df is None or getattr(df, "empty", True):
        return []

    bars: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        day = str(row.get("日期") or "").strip()
        close = _safe_float(row.get("收盘"))
        if not day or close is None:
            continue
        bars.append(
            {
                "date": day,
                "open": _safe_float(row.get("开盘")),
                "close": close,
                "high": _safe_float(row.get("最高")),
                "low": _safe_float(row.get("最低")),
                "volume": _safe_float(row.get("成交量")),
                "amount": _safe_float(row.get("成交额")),
            }
        )
    return bars[-DAILY_WINDOW_DAYS:]


def _fetch_index_intraday(code: str, day: date) -> List[Dict[str, Any]]:
    """One-minute bars: Tencent → akshare → Sina (today only)."""

    try:
        points = _fetch_intraday_tencent(code)
    except Exception as exc:  # noqa: BLE001 - fall back to akshare
        logger.info("[IndexDashboard] 腾讯分时失败 %s: %s，尝试 akshare", code, exc)
        points = []
    if points:
        return points

    symbol = code[2:] if code[:2].isalpha() else code
    try:
        points = _fetch_intraday_akshare(symbol, day)
    except Exception as exc:  # noqa: BLE001 - fall back to sina
        logger.info("[IndexDashboard] akshare 分时失败 %s: %s，尝试新浪分时", symbol, exc)
        points = []
    if points:
        return points

    try:
        return _fetch_intraday_sina(code, day)
    except Exception as exc:  # noqa: BLE001 - display path
        logger.info("[IndexDashboard] 新浪分时失败 %s: %s", code, exc)
        return []


def _fetch_intraday_sina(code: str, day: date) -> List[Dict[str, Any]]:
    """Sina minute line; only usable for the current session (no date in payload)."""

    if day != get_market_now("cn").date():
        return []

    import requests

    response = requests.get(
        SINA_MINLINE_URL.format(code=code),
        headers={"Referer": "https://finance.sina.com.cn"},
        timeout=REALTIME_REQUEST_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json() or {}
    rows = ((payload.get("result") or {}).get("data")) or []

    points: List[Dict[str, Any]] = []
    for row in rows:
        stamp = str(row.get("m") or "").strip()
        price = _safe_float(row.get("p"))
        if len(stamp) < 5 or price is None:
            continue
        points.append(
            {
                "time": stamp[:5],
                "price": price,
                "avg": _safe_float(row.get("avg_p")),
                "volume": _safe_float(row.get("v")),
            }
        )
    return points


def _fetch_intraday_akshare(symbol: str, day: date) -> List[Dict[str, Any]]:
    import akshare as ak

    df = ak.index_zh_a_hist_min_em(
        symbol=symbol,
        period="1",
        start_date=f"{day.isoformat()} 09:30:00",
        end_date=f"{day.isoformat()} 15:00:00",
    )
    if df is None or getattr(df, "empty", True):
        return []

    points: List[Dict[str, Any]] = []
    for _, row in df.iterrows():
        stamp = str(row.get("时间") or "").strip()
        price = _safe_float(row.get("收盘"))
        if not stamp or price is None:
            continue
        points.append(
            {
                "time": stamp[-8:-3] if len(stamp) >= 8 else stamp,
                "price": price,
                "avg": _safe_float(row.get("均价")),
                "volume": _safe_float(row.get("成交量")),
            }
        )
    return points


def _request_json(url: str) -> Dict[str, Any]:
    import requests

    response = requests.get(url, timeout=REALTIME_REQUEST_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()


def _fetch_daily_tencent(code: str) -> List[Dict[str, Any]]:
    payload = _request_json(TENCENT_KLINE_URL.format(code=code, count=DAILY_WINDOW_DAYS))
    node = (payload.get("data") or {}).get(code) or {}
    rows = node.get("qfqday") or node.get("day") or []
    bars: List[Dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 6:
            continue
        close = _safe_float(row[2])
        if close is None:
            continue
        bars.append(
            {
                "date": str(row[0]),
                "open": _safe_float(row[1]),
                "close": close,
                "high": _safe_float(row[3]),
                "low": _safe_float(row[4]),
                "volume": _safe_float(row[5]),
            }
        )
    return bars[-DAILY_WINDOW_DAYS:]


def _fetch_intraday_tencent(code: str) -> List[Dict[str, Any]]:
    payload = _request_json(TENCENT_MINUTE_URL.format(code=code))
    node = ((payload.get("data") or {}).get(code) or {}).get("data") or {}
    points: List[Dict[str, Any]] = []
    for row in node.get("data") or []:
        parts = str(row).split()
        if len(parts) < 2 or len(parts[0]) < 4:
            continue
        price = _safe_float(parts[1])
        if price is None:
            continue
        points.append(
            {
                "time": f"{parts[0][:2]}:{parts[0][2:4]}",
                "price": price,
                "avg": None,
                "volume": _safe_float(parts[2]) if len(parts) > 2 else None,
            }
        )
    return points


# ---------------------------------------------------------------------------
# public builder
# ---------------------------------------------------------------------------
def build_index_dashboard(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Assemble realtime + intraday + daily payload for the three indices."""

    phase = market_phase(now)
    moment = get_market_now("cn", current_time=now)
    session_day = _session_date(moment)

    specs: List[Tuple[str, float, Callable[[], Any]]] = [
        ("realtime", REALTIME_TTL_SECONDS, _fetch_realtime)
    ]
    for meta in DASHBOARD_INDEXES:
        symbol = meta["symbol"]
        specs.append(
            (
                f"daily:{symbol}",
                DAILY_TTL_SECONDS,
                lambda meta=meta: _fetch_index_daily(meta["code"], moment.date()),
            )
        )
        specs.append(
            (
                f"intraday:{symbol}:{session_day.isoformat()}",
                INTRADAY_TTL_SECONDS,
                lambda meta=meta, day=session_day: _fetch_index_intraday(meta["code"], day),
            )
        )

    values: Dict[str, Tuple[Any, bool]] = {}
    pending: List[Tuple[str, Callable[[], Any]]] = []
    for key, ttl, loader in specs:
        cached, fresh = _cache_lookup(key, ttl)
        values[key] = (cached, (not fresh) and cached is not None)
        if not fresh and _can_fetch(key):
            pending.append((key, loader))

    results = _parallel_fetch(pending, FETCH_TIMEOUT_SECONDS) if pending else {}
    for key, loader in pending:
        status, payload = results.get(key, ("timeout", None))
        if status == "ok":
            _cache_store(key, payload)
            values[key] = (payload, False)
            continue
        _mark_failed(key)
        logger.warning("[IndexDashboard] %s 数据源失败: %s", key, payload)

    realtime_rows, realtime_stale = values["realtime"]
    realtime_by_code = {
        str(row.get("code")): row for row in (realtime_rows or []) if row.get("code")
    }

    indices: List[Dict[str, Any]] = []
    errors: List[str] = []
    for meta in DASHBOARD_INDEXES:
        symbol = meta["symbol"]
        daily, daily_stale = values[f"daily:{symbol}"]
        intraday, intraday_stale = values[f"intraday:{symbol}:{session_day.isoformat()}"]
        if not daily:
            errors.append(f"{meta['name']} 日线不可用")
        if not intraday:
            errors.append(f"{meta['name']} 分时不可用")

        indices.append(
            {
                "code": meta["code"],
                "name": meta["name"],
                "realtime": realtime_by_code.get(meta["code"]),
                "realtime_stale": bool(realtime_stale),
                "intraday": {
                    "date": session_day.isoformat(),
                    "points": intraday or [],
                    "stale": bool(intraday_stale),
                },
                "daily": {
                    "bars": daily or [],
                    "stale": bool(daily_stale),
                },
            }
        )

    return {
        "as_of": moment.isoformat(timespec="seconds"),
        "market": phase,
        "indices": indices,
        "errors": errors,
    }


def reset_index_cache() -> None:
    """Drop the in-process cache (tests / long-lived workers)."""

    with _CACHE_LOCK:
        _CACHE.clear()
        _FAILED_UNTIL.clear()


__all__ = [
    "DASHBOARD_INDEXES",
    "build_index_dashboard",
    "market_phase",
    "reset_index_cache",
]
