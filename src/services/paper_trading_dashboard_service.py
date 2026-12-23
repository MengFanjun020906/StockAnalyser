# -*- coding: utf-8 -*-
"""Read-only dashboard data for the paper-trading shadow books.

The service is a pure consumer: it opens the ``a.db`` / ``b.db`` ledgers read
only and never writes trades, positions or NAV.  Intraday numbers are an
estimate for display only — the official NAV is still the 18:00 settlement.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import date, datetime
from typing import Any, Dict, List, Optional

from src.agent.paper_trading.store import PaperTradingStore, store_path_for
from src.config import get_config
from src.core.trading_calendar import get_market_now
from src.data.stock_mapping import STOCK_NAME_MAP
from src.services.market_index_service import market_phase

logger = logging.getLogger(__name__)

BOOKS = ("A", "B", "C", "E")
BOOK_LABELS = {
    "A": "A 账本 · AI 动作驱动",
    "B": "B 账本 · 价格触发",
    "C": "C 账本 · 首选回踩",
    "E": "E 账本 · 首选动态",
}

QUOTE_TTL_SECONDS = 25.0
QUOTE_REQUEST_TIMEOUT_SECONDS = 5.0
TENCENT_QUOTE_URL = "https://qt.gtimg.cn/q={codes}"

_QUOTE_CACHE: Dict[str, tuple[float, Optional[float]]] = {}
_QUOTE_LOCK = threading.Lock()
_QUOTE_FETCH_LOCK = threading.Lock()
_NAME_CACHE: Dict[str, str] = {}


def _normalize_book(book: Optional[str]) -> str:
    value = str(book or "A").strip().upper()
    return value if value in BOOKS else "A"


def _num(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _pct(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator * 100.0, 2)


def _max_drawdown_pct(values: List[float]) -> Optional[float]:
    """Peak-to-trough drawdown of an equity series, as a negative percentage."""

    peak: Optional[float] = None
    worst = 0.0
    for value in values:
        if value is None or value <= 0:
            continue
        if peak is None or value > peak:
            peak = value
            continue
        if peak:
            worst = min(worst, (value - peak) / peak * 100.0)
    return round(worst, 2) if values else None


def _tencent_code(symbol: str) -> Optional[str]:
    text = str(symbol or "").strip()
    if len(text) != 6 or not text.isdigit():
        return None
    if text.startswith("6"):
        return f"sh{text}"
    if text.startswith(("0", "3")):
        return f"sz{text}"
    return None


def _fetch_tencent_quotes(symbols: List[str]) -> Dict[str, tuple[Optional[float], Optional[str]]]:
    """Batch quote (price + name) for A-share symbols in one bounded request."""

    import requests

    code_map = {symbol: _tencent_code(symbol) for symbol in symbols}
    codes = [code for code in code_map.values() if code]
    if not codes:
        return {}

    try:
        response = requests.get(
            TENCENT_QUOTE_URL.format(codes=",".join(codes)),
            timeout=QUOTE_REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        response.encoding = "gbk"
    except Exception as exc:  # noqa: BLE001 - display path
        logger.info("[PaperDashboard] 实时行情批量获取失败: %s", exc)
        return {}

    by_code = {code: symbol for symbol, code in code_map.items() if code}
    quotes: Dict[str, tuple[Optional[float], Optional[str]]] = {}
    for line in (response.text or "").splitlines():
        if "v_" not in line or "=" not in line:
            continue
        head, payload = line.split("=", 1)
        symbol = by_code.get(head.replace("v_", "").strip())
        fields = payload.strip().strip('";').split("~")
        if symbol is None or len(fields) < 4:
            continue
        quotes[symbol] = (_num(fields[3]), fields[1] or None)
    return quotes


class PaperTradingDashboardService:
    """Read-only view over the shadow ledgers."""

    def __init__(self, config: Any = None, now: Optional[datetime] = None):
        self._config = config or get_config()
        self._now = now
        self._phase = market_phase(now)

    # ------------------------------------------------------------------
    # plumbing
    # ------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return bool(getattr(self._config, "agent_paper_trading_enabled", False))

    def _initial_cash(self) -> float:
        return float(
            getattr(self._config, "agent_paper_trading_initial_cash", 100000.0) or 100000.0
        )

    def _store_path(self, book: str):
        return store_path_for(self._config, book)

    def _open_store(self, book: str) -> Optional[PaperTradingStore]:
        path = self._store_path(book)
        if not path.exists():
            return None
        try:
            return PaperTradingStore(path, book)
        except Exception as exc:  # noqa: BLE001 - display path
            logger.warning("[PaperDashboard] 打开 %s 账本失败: %s", book, exc)
            return None

    def _today(self) -> date:
        return get_market_now("cn", current_time=self._now).date()

    def _live_quotes(self, symbols: List[str]) -> Dict[str, float]:
        """Latest available prices for held symbols, one bounded batch quote request.

        The quote endpoint keeps returning the latest close after the session,
        so this also runs outside trading hours; callers decide whether the
        price counts as realtime or as a close quote.
        """

        if not symbols:
            return {}
        if not bool(getattr(self._config, "enable_realtime_quote", False)):
            return {}

        now = time.monotonic()
        prices: Dict[str, float] = {}
        missing: List[str] = []
        for symbol in symbols:
            with _QUOTE_LOCK:
                hit = _QUOTE_CACHE.get(symbol)
            if hit is not None and now - hit[0] < QUOTE_TTL_SECONDS:
                if hit[1] is not None:
                    prices[symbol] = hit[1]
            else:
                missing.append(symbol)

        if not missing:
            return prices

        with _QUOTE_FETCH_LOCK:
            now = time.monotonic()
            still_missing: List[str] = []
            for symbol in missing:
                with _QUOTE_LOCK:
                    hit = _QUOTE_CACHE.get(symbol)
                if hit is not None and now - hit[0] < QUOTE_TTL_SECONDS:
                    if hit[1]:
                        prices[symbol] = hit[1]
                else:
                    still_missing.append(symbol)

            if not still_missing:
                return prices

            fetched = _fetch_tencent_quotes(still_missing)
            stamp = time.monotonic()
            with _QUOTE_LOCK:
                for symbol in still_missing:
                    price, name = fetched.get(symbol, (None, None))
                    _QUOTE_CACHE[symbol] = (stamp, price)
                    if name:
                        _NAME_CACHE[symbol] = name
                    if price:
                        prices[symbol] = price
        return prices

    def _estimate_positions_market_value(
        self, positions: List[Dict[str, Any]], latest_as_of: Optional[str]
    ) -> Optional[tuple[float, bool]]:
        """Latest-price market value for held positions, or None when unavailable.

        Realtime quotes are used while the session is live; after the close the
        quote endpoint still returns today's close, covering the gap before the
        evening settlement writes today's NAV.
        """

        if not positions:
            return None
        is_live = bool(self._phase.get("is_live"))
        today = self._today().isoformat()
        pending = bool(self._phase.get("is_trading_day")) and (
            not latest_as_of or latest_as_of < today
        )
        post_close_gap = self._phase.get("phase") == "closed" and pending
        if not (is_live or post_close_gap):
            return None

        quotes = self._live_quotes([str(pos["symbol"]) for pos in positions])
        if not is_live and not quotes:
            return None

        market_value = 0.0
        missing = 0
        for pos in positions:
            symbol = str(pos["symbol"])
            price = quotes.get(symbol)
            if price is None:
                price = _num(pos.get("last_price")) or 0.0
                missing += 1
            market_value += int(pos.get("quantity") or 0) * price
        return market_value, missing > 0

    def _stock_names(self, symbols: List[str]) -> Dict[str, str]:
        names: Dict[str, str] = {}
        for symbol in symbols:
            name = _NAME_CACHE.get(symbol) or STOCK_NAME_MAP.get(symbol)
            if name:
                names[symbol] = str(name)
        return names

    def _trading_days_between(self, start: Optional[str], end: Optional[str]) -> Optional[int]:
        if not start or not end or end <= start:
            return 0 if start == end else None
        try:
            from sqlalchemy import select

            from src.storage import DatabaseManager, StockDaily

            manager = DatabaseManager.get_instance()
            with manager.get_session() as session:
                rows = session.execute(
                    select(StockDaily.date)
                    .where(StockDaily.date > date.fromisoformat(start))
                    .where(StockDaily.date <= date.fromisoformat(end))
                    .distinct()
                ).all()
            return len({row[0] for row in rows if row[0] is not None})
        except Exception as exc:  # noqa: BLE001 - fall back to calendar days
            logger.debug("[PaperDashboard] 交易日统计失败: %s", exc)
            try:
                delta = date.fromisoformat(end) - date.fromisoformat(start)
                return max(0, delta.days)
            except ValueError:
                return None

    def _settlement_block(self, latest_as_of: Optional[str]) -> Dict[str, Any]:
        today = self._today()
        if not self._phase.get("is_trading_day"):
            return {
                "state": "non_trading_day",
                "settled_as_of": latest_as_of,
                "message": "非交易日，展示最近一次结算净值",
            }
        if latest_as_of and latest_as_of >= today.isoformat():
            return {
                "state": "settled",
                "settled_as_of": latest_as_of,
                "message": "今日净值已结算",
            }
        return {
            "state": "pending",
            "settled_as_of": latest_as_of,
            "message": "今日净值将在收盘后结算（默认 18:00）",
        }

    # ------------------------------------------------------------------
    # risk settings / state
    # ------------------------------------------------------------------
    def _risk_block(self, navs: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Risk settings plus the current settled drawdown state."""

        threshold = float(getattr(self._config, "agent_paper_trading_max_drawdown_pct", 0.0) or 0.0)
        cap = float(getattr(self._config, "agent_paper_trading_position_cap_pct", 0.0) or 0.0)

        equities = [float(row["equity"]) for row in (navs or []) if row.get("equity")]
        drawdown: Optional[float] = None
        peak: Optional[float] = None
        if equities:
            peak = max(equities)
            drawdown = round((equities[-1] - peak) / peak * 100.0, 2) if peak > 0 else 0.0

        triggered = bool(threshold > 0 and drawdown is not None and drawdown <= -threshold)
        return {
            "max_drawdown_pct": threshold,
            "position_cap_pct": cap,
            "current_drawdown_pct": drawdown,
            "peak_equity": round(peak, 2) if peak is not None else None,
            "triggered": triggered,
            "stop_opening": triggered,
            "hold_through_stop_loss": triggered,
        }

    def risk_config(self) -> Dict[str, Any]:
        """Current risk settings plus the `.env` file that backs them."""

        from src.core.config_manager import ConfigManager

        return {
            "position_cap_pct": float(
                getattr(self._config, "agent_paper_trading_position_cap_pct", 0.0) or 0.0
            ),
            "max_drawdown_pct": float(
                getattr(self._config, "agent_paper_trading_max_drawdown_pct", 0.0) or 0.0
            ),
            "env_file": str(ConfigManager().env_path),
        }

    # ------------------------------------------------------------------
    # overview
    # ------------------------------------------------------------------
    def overview(self, book: Optional[str] = None) -> Dict[str, Any]:
        book = _normalize_book(book)
        payload: Dict[str, Any] = {
            "enabled": self.enabled,
            "book": book,
            "book_label": BOOK_LABELS[book],
            "available": False,
            "market": self._phase,
            "message": "",
            "as_of": None,
            "account": None,
            "intraday": None,
            "settlement": self._settlement_block(None),
            "trades_today": [],
            "risk": self._risk_block(),
        }

        if not self.enabled:
            payload["message"] = (
                "模拟盘未启用：请在服务器设置 AGENT_PAPER_TRADING_ENABLED=true 后重启服务"
            )
            return payload

        store = self._open_store(book)
        if store is None:
            payload["message"] = (
                "账本尚未初始化：首次收盘结算后才会生成（默认交易日 18:00 自动执行，"
                "也可手动运行 scripts/run_paper_trading.py）"
            )
            return payload

        navs = store.nav_curve()
        if not navs:
            payload["message"] = "账本已初始化，等待首次收盘结算"
            return payload

        payload["risk"] = self._risk_block(navs)
        if book in ("C", "E"):
            payload["risk"]["hold_through_stop_loss"] = False
        initial_cash = store.initial_cash() or self._initial_cash()
        latest = navs[-1]
        previous = navs[-2] if len(navs) >= 2 else None
        equity = _num(latest.get("equity")) or 0.0
        cash = _num(latest.get("cash")) or 0.0
        market_value = _num(latest.get("market_value")) or 0.0
        day_base = _num(previous.get("equity")) if previous else initial_cash
        benchmark_nav = _num(latest.get("benchmark_nav"))

        total_return = equity - initial_cash
        total_return_pct = _pct(total_return, initial_cash)
        benchmark_return_pct = (
            _pct(benchmark_nav - initial_cash, initial_cash) if benchmark_nav else None
        )
        excess_pct = (
            round(total_return_pct - benchmark_return_pct, 2)
            if total_return_pct is not None and benchmark_return_pct is not None
            else None
        )

        payload["available"] = True
        payload["as_of"] = latest.get("as_of")
        payload["execution_history"] = store.recent_execution(latest["as_of"])
        payload["settlement"] = self._settlement_block(latest.get("as_of"))
        payload["account"] = {
            "initial_cash": round(initial_cash, 2),
            "cash": round(cash, 2),
            "market_value": round(market_value, 2),
            "equity": round(equity, 2),
            "positions_count": int(latest.get("positions_count") or 0),
            "total_return": round(total_return, 2),
            "total_return_pct": total_return_pct,
            "today_return": round(equity - day_base, 2),
            "today_return_pct": _pct(equity - day_base, day_base),
            "return_base_as_of": previous.get("as_of") if previous else None,
            "benchmark_nav": round(benchmark_nav, 2) if benchmark_nav else None,
            "benchmark_return_pct": benchmark_return_pct,
            "excess_return_pct": excess_pct,
            "max_drawdown_pct": _max_drawdown_pct(
                [_num(row.get("equity")) or 0.0 for row in navs]
            ),
        }

        positions = store.positions_on(latest.get("as_of")) if latest.get("as_of") else []
        estimate = self._estimate_positions_market_value(positions, latest.get("as_of"))
        if estimate is not None:
            est_mv, stale = estimate
            is_live = bool(self._phase.get("is_live"))
            est_equity = cash + est_mv
            payload["intraday"] = {
                "available": True,
                "basis": "realtime" if is_live else "close",
                "equity": round(est_equity, 2),
                "cash": round(cash, 2),
                "market_value": round(est_mv, 2),
                "total_return": round(est_equity - initial_cash, 2),
                "total_return_pct": _pct(est_equity - initial_cash, initial_cash),
                "today_return": round(est_equity - day_base, 2),
                "today_return_pct": _pct(est_equity - day_base, day_base),
                "quote_as_of": self._phase.get("as_of"),
                "stale": stale,
                "note": (
                    "盘中估值仅用于展示，不写入账本"
                    if is_live
                    else "收盘后按最新收盘价估算，仅用于展示，不写入账本"
                ),
            }

        today = self._today()
        try:
            payload["trades_today"] = [
                _trade_row(item) for item in store.trades_on(today.isoformat())
            ]
        except Exception as exc:  # noqa: BLE001
            logger.debug("[PaperDashboard] 当日成交读取失败: %s", exc)

        return payload

    # ------------------------------------------------------------------
    # positions
    # ------------------------------------------------------------------
    def positions(self, book: Optional[str] = None) -> Dict[str, Any]:
        book = _normalize_book(book)
        store = self._open_store(book) if self.enabled else None
        if store is None:
            return {
                "enabled": self.enabled,
                "book": book,
                "as_of": None,
                "message": "账本尚未初始化" if self.enabled else "模拟盘未启用",
                "items": [],
            }

        navs = store.nav_curve()
        if not navs:
            return {
                "enabled": True,
                "book": book,
                "as_of": None,
                "message": "尚无结算记录",
                "items": [],
            }

        latest_nav = navs[-1]
        as_of = latest_nav.get("as_of")
        settled_cash = _num(latest_nav.get("cash")) or 0.0
        settled_equity = _num(latest_nav.get("equity")) or 0.0
        rows = store.positions_on(as_of) if as_of else []
        symbols = [str(row["symbol"]) for row in rows]
        quotes = self._live_quotes(symbols)
        names = self._stock_names(symbols)
        entry_dates = {
            str(item.get("decision_id")): item.get("entry_as_of")
            for item in store.list_decisions()
            if item.get("decision_id")
        }

        items: List[Dict[str, Any]] = []
        for row in rows:
            symbol = str(row["symbol"])
            quantity = int(row.get("quantity") or 0)
            avg_price = _num(row.get("avg_price")) or 0.0
            live_price = quotes.get(symbol)
            last_price = _num(row.get("last_price")) or avg_price
            current_price = live_price if live_price is not None else last_price
            market_value = round(quantity * current_price, 2)
            settled_market_value = round(quantity * last_price, 2)
            cost = quantity * avg_price
            pnl = market_value - cost
            entry_as_of = entry_dates.get(str(row.get("decision_id") or ""))
            items.append(
                {
                    "symbol": symbol,
                    "name": names.get(symbol) or symbol,
                    "quantity": quantity,
                    "available_quantity": int(row.get("available_quantity") or 0),
                    "avg_price": round(avg_price, 3),
                    "last_price": round(last_price, 3),
                    "current_price": round(current_price, 3),
                    # Outside the session the quote is the latest close, so it
                    # is labelled close even though it came from the quote API.
                    "price_source": (
                        "realtime"
                        if live_price is not None and self._phase.get("is_live")
                        else "close"
                    ),
                    "market_value": market_value,
                    "settled_market_value": settled_market_value,
                    "cost": round(cost, 2),
                    "unrealized_pnl": round(pnl, 2),
                    "unrealized_pnl_pct": _pct(pnl, cost),
                    "stop_loss": _num(row.get("stop_loss")),
                    "target_1": _num(row.get("target_1")),
                    "target_2": _num(row.get("target_2")),
                    "target_1_exit_ratio": _num(row.get("target_1_exit_ratio")),
                    "target_1_done": bool(row.get("target_1_done")),
                    "entry_as_of": entry_as_of,
                    "holding_days": self._trading_days_between(entry_as_of, as_of),
                    "decision_id": row.get("decision_id"),
                }
            )

        total_value = sum(item["market_value"] for item in items)
        total_settled_value = sum(item["settled_market_value"] for item in items)
        # Display equity uses the same prices as the table, so the position
        # weights and the overview "仓位" metric share one denominator.
        equity = round(settled_cash + total_value, 2)
        for item in items:
            item["weight_pct"] = _pct(item["market_value"], equity)
        # A recomputed snapshot should match the settled NAV row; a mismatch
        # means the ledger was written by something other than the runner.
        nav_market_value = _num(latest_nav.get("market_value"))
        settled_mismatch = bool(
            nav_market_value is not None
            and abs(round(total_settled_value, 2) - round(nav_market_value, 2)) > 0.01
        )

        return {
            "enabled": True,
            "book": book,
            "as_of": as_of,
            "market": self._phase,
            "items": items,
            "cash": round(settled_cash, 2),
            "equity": equity,
            "total_market_value": round(total_value, 2),
            "settled_market_value": round(total_settled_value, 2),
            "settled_equity": round(settled_equity, 2),
            "nav_market_value": round(nav_market_value, 2) if nav_market_value is not None else None,
            "settled_mismatch": settled_mismatch,
            "total_unrealized_pnl": round(sum(item["unrealized_pnl"] for item in items), 2),
            "weight_basis": "equity",
            "note": "仓位 = 展示市值 / 总资产（现金 + 展示市值）；settled_* 为最近一次收盘结算口径",
        }

    # ------------------------------------------------------------------
    # nav / trades / decisions
    # ------------------------------------------------------------------
    def nav(self, book: Optional[str] = None, limit: int = 500) -> Dict[str, Any]:
        book = _normalize_book(book)
        store = self._open_store(book) if self.enabled else None
        if store is None:
            return {"enabled": self.enabled, "book": book, "initial_cash": None, "points": []}

        initial_cash = store.initial_cash() or self._initial_cash()
        curve = store.nav_curve()
        total = len(curve)
        capped = max(1, min(int(limit or 500), 2000))
        points = []
        for row in curve[-capped:]:
            equity = _num(row.get("equity")) or 0.0
            benchmark_nav = _num(row.get("benchmark_nav"))
            points.append(
                {
                    "as_of": row.get("as_of"),
                    "cash": _num(row.get("cash")),
                    "market_value": _num(row.get("market_value")),
                    "equity": equity,
                    "nav": round(equity / initial_cash, 6) if initial_cash else None,
                    "benchmark_nav": benchmark_nav,
                    "benchmark_relative": (
                        round(benchmark_nav / initial_cash, 6) if benchmark_nav else None
                    ),
                }
            )

        return {
            "enabled": True,
            "book": book,
            "initial_cash": round(initial_cash, 2),
            "total_points": total,
            "returned_points": len(points),
            "points": points,
        }

    def trades(self, book: Optional[str] = None, limit: int = 100) -> Dict[str, Any]:
        book = _normalize_book(book)
        store = self._open_store(book) if self.enabled else None
        if store is None:
            return {"enabled": self.enabled, "book": book, "items": []}
        return {
            "enabled": True,
            "book": book,
            "items": [_trade_row(item) for item in store.recent_trades(limit)],
        }

    def decisions(self, book: Optional[str] = None, limit: int = 500) -> Dict[str, Any]:
        book = _normalize_book(book)
        store = self._open_store(book) if self.enabled else None
        if store is None:
            return {"enabled": self.enabled, "book": book, "items": [], "stats": None}

        items = []
        for row in sorted(store.list_decisions(), key=lambda item: item.get("entry_as_of") or "", reverse=True):
            entry_price = _num(row.get("entry_price")) or 0.0
            items.append(
                {
                    "decision_id": row.get("decision_id"),
                    "symbol": row.get("symbol"),
                    "source": row.get("source"),
                    "entry_as_of": row.get("entry_as_of"),
                    "entry_price": entry_price,
                    "quantity": int(row.get("quantity") or 0),
                    "entry_fees": _num(row.get("entry_fees")),
                    "status": row.get("status"),
                    "exit_as_of": row.get("exit_as_of"),
                    "exit_price": _num(row.get("exit_price")),
                    "realized_return": _num(row.get("realized_return")),
                    "t5_date": row.get("t5_date"),
                    "t5_return": _num(row.get("t5_return")),
                    "t20_date": row.get("t20_date"),
                    "t20_return": _num(row.get("t20_return")),
                    "close_in_zone": (
                        None if row.get("close_in_zone") is None else bool(row.get("close_in_zone"))
                    ),
                }
            )
        closed = [item for item in items if item["status"] == "closed"]
        wins = [item for item in closed if (item["realized_return"] or 0) > 0]
        total = len(items)
        capped = max(1, min(int(limit or 500), 2000))
        return {
            "enabled": True,
            "book": book,
            "items": items[:capped],
            "total_items": total,
            "returned_items": min(total, capped),
            "stats": {
                "total": total,
                "open": sum(1 for item in items if item["status"] == "open"),
                "closed": len(closed),
                "win_count": len(wins),
                "win_rate": _pct(len(wins), len(closed)),
            },
        }

    def books(self) -> Dict[str, Any]:
        """Compact A/B comparison for the page header tabs."""

        summaries = []
        for book in BOOKS:
            store = self._open_store(book) if self.enabled else None
            summary: Dict[str, Any] = {
                "book": book,
                "label": BOOK_LABELS[book],
                "available": False,
                "as_of": None,
                "equity": None,
                "return_pct": None,
                "positions_count": 0,
            }
            if store is not None:
                navs = store.nav_curve()
                if navs:
                    latest = navs[-1]
                    initial_cash = store.initial_cash() or self._initial_cash()
                    as_of = latest.get("as_of")
                    positions = store.positions_on(as_of) if as_of else []
                    estimate = self._estimate_positions_market_value(positions, as_of)
                    if estimate is not None:
                        equity = (_num(latest.get("cash")) or 0.0) + estimate[0]
                    else:
                        equity = _num(latest.get("equity")) or 0.0
                    summary.update(
                        {
                            "available": True,
                            "as_of": as_of,
                            "equity": round(equity, 2),
                            "return_pct": _pct(equity - initial_cash, initial_cash),
                            "positions_count": int(latest.get("positions_count") or 0),
                        }
                    )
            summaries.append(summary)

        return {"enabled": self.enabled, "market": self._phase, "books": summaries}


def _trade_row(item: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "trade_id": item.get("trade_id"),
        "as_of": item.get("as_of"),
        "symbol": item.get("symbol"),
        "side": item.get("side"),
        "quantity": int(item.get("quantity") or 0),
        "price": _num(item.get("price")),
        "fees": _num(item.get("fees")),
        "amount": _num(item.get("amount")),
        "reason": item.get("reason"),
        "decision_id": item.get("decision_id"),
        "close_in_zone": (
            None if item.get("close_in_zone") is None else bool(item.get("close_in_zone"))
        ),
    }


def _format_pct(value: float) -> str:
    return f"{float(value):g}"


RISK_CONFIG_KEYS = {
    "position_cap_pct": "AGENT_PAPER_TRADING_POSITION_CAP_PCT",
    "max_drawdown_pct": "AGENT_PAPER_TRADING_MAX_DRAWDOWN_PCT",
}


def update_risk_config(
    *,
    position_cap_pct: Optional[float] = None,
    max_drawdown_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Persist the provided risk knobs into the server `.env` and reload config.

    A ``None`` field means "leave as-is": partial updates never zero out the
    knob the caller did not send.
    """

    from src.config import Config
    from src.core.config_manager import ConfigManager

    manager = ConfigManager()
    updates = []
    if position_cap_pct is not None:
        updates.append((RISK_CONFIG_KEYS["position_cap_pct"], _format_pct(position_cap_pct)))
    if max_drawdown_pct is not None:
        updates.append((RISK_CONFIG_KEYS["max_drawdown_pct"], _format_pct(max_drawdown_pct)))
    if not updates:
        raise ValueError("no risk knob provided")

    updated_keys, _skipped, version = manager.apply_updates(
        updates=updates,
        sensitive_keys=set(),
        mask_token="******",
    )
    # The running process reads these keys from os.environ first, so keep it in
    # sync with the file; otherwise a reload would keep serving the old values.
    for key, value in updates:
        os.environ[key] = value
    Config.reset_instance()
    config = get_config()
    return {
        "position_cap_pct": float(
            getattr(config, "agent_paper_trading_position_cap_pct", 0.0) or 0.0
        ),
        "max_drawdown_pct": float(
            getattr(config, "agent_paper_trading_max_drawdown_pct", 0.0) or 0.0
        ),
        "updated_keys": updated_keys,
        "config_version": version,
        "env_file": str(manager.env_path),
        "runtime_scope": "当前进程 .env 与 os.environ；多 worker / 容器重建需重启或挂载持久卷",
    }


def reset_quote_cache() -> None:
    """Drop the in-process quote cache (tests)."""

    with _QUOTE_LOCK:
        _QUOTE_CACHE.clear()


__all__ = [
    "BOOKS",
    "BOOK_LABELS",
    "PaperTradingDashboardService",
    "reset_quote_cache",
    "update_risk_config",
]
