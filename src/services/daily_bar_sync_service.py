# -*- coding: utf-8 -*-
"""Keep the main DB's whole-market daily bars complete for every session.

The analysis pipeline fetches bars per symbol on demand, but paper-trading
settlement and decision-outcome review read ``stock_daily`` from the main DB.
That table is filled by ``scripts/sync_main_db_daily.py`` (one Tushare
``daily(trade_date=...)`` call per missing session).  It used to be step 1b of
``scripts/daily_run.sh`` only, so a day without a manual ``daily_run.sh`` left
the whole session missing and every settlement that evening returned ``no_bar``.

This module turns that step into an idempotent background task: complete
sessions are skipped without any API call, unpublished sessions are retried on
the next tick, and one failing session never blocks the others.
"""

from __future__ import annotations

import importlib.util
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.config import get_config

logger = logging.getLogger(__name__)

SYNC_INTERVAL_SECONDS = 1800
# The background task only has to repair a few recent sessions; the full
# 30-session audit belongs to ``scripts/daily_run.sh``.
LOOKBACK_SESSIONS = 5
# Statuses that mean "this session needs no further action".
_SETTLED_STATUSES = {"skipped_complete", "synced"}
_SYNC_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sync_main_db_daily.py"
_sync_func: Optional[Callable[..., Dict[str, Any]]] = None


def _load_sync_func() -> Callable[..., Dict[str, Any]]:
    """Load the sync implementation without importing ``scripts`` as a package."""

    global _sync_func
    if _sync_func is None:
        spec = importlib.util.spec_from_file_location(
            "stockanalyser_sync_main_db_daily", _SYNC_SCRIPT
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(f"无法加载 {_SYNC_SCRIPT}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _sync_func = module.sync_main_db_daily
    return _sync_func


def _recent_sessions(moment: datetime, count: int) -> List[str]:
    """Recent completed A-share sessions from the shared trading calendar.

    Sequoia's own dates are not trustworthy for this: it is refreshed by
    ``daily_run.sh step 1``, so any day that step missed is also missing there.
    """

    from datetime import timedelta

    from src.core.trading_calendar import get_effective_trading_date, is_market_open

    session = get_effective_trading_date("cn", current_time=moment)
    sessions: List[str] = []
    cursor = session
    # Walk back at most 3x the window so long holidays still terminate.
    for _ in range(max(1, count) * 3):
        if cursor.weekday() < 5 and is_market_open("cn", cursor):
            sessions.append(cursor.isoformat())
            if len(sessions) >= count:
                break
        cursor -= timedelta(days=1)
    return sorted(set(sessions))


def _summarize(summary: Dict[str, Any]) -> Dict[str, Any]:
    days = summary.get("days") or []
    statuses = {str(day.get("date")): day.get("status") for day in days if day.get("date")}
    pending = {
        day: status
        for day, status in statuses.items()
        if status not in _SETTLED_STATUSES
    }
    return {
        "status": "ok",
        "target_date": summary.get("target_date"),
        "inserted_rows": int(summary.get("inserted_rows") or 0),
        "inserted_adj_rows": int(summary.get("inserted_adj_rows") or 0),
        "sessions": statuses,
        "pending_sessions": pending,
        "errors": summary.get("errors") or [],
    }


def run_daily_bar_sync_once(
    *,
    config: Any = None,
    now: Optional[datetime] = None,
    sync_func: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """Run one idempotent sync; safe to call on every scheduler tick."""

    config = config if config is not None else get_config()
    moment = now or datetime.now()

    def _log_line(message: str) -> None:
        text = str(message)
        # The script prints one JSON line per session; keep skipped days quiet so
        # a half-hourly tick does not flood the scheduler log.
        if "[WARN]" in text or "[ERROR]" in text or any(
            f'"status": "{status}"' in text for status in ("synced", "upstream_not_published", "error")
        ):
            logger.info("[DailyBarSync] %s", text)
        else:
            logger.debug("[DailyBarSync] %s", text)

    try:
        sync = sync_func or _load_sync_func()
        summary = sync(
            lookback_sessions=LOOKBACK_SESSIONS,
            candidate_dates=_recent_sessions(moment, LOOKBACK_SESSIONS),
            logger=_log_line,
        )
    except Exception as exc:  # noqa: BLE001 - a data gap must not kill the scheduler
        logger.warning("[DailyBarSync] 同步失败 (now=%s): %s", moment.isoformat(), exc, exc_info=True)
        return {"status": "failed", "error": f"{type(exc).__name__}: {exc}"}

    result = _summarize(summary or {})
    if result["inserted_rows"] or result["errors"] or result["pending_sessions"]:
        logger.info(
            "[DailyBarSync] target=%s 新增日线=%s 复权因子=%s 待补交易日=%s 错误=%s",
            result["target_date"],
            result["inserted_rows"],
            result["inserted_adj_rows"],
            list(result["pending_sessions"]),
            result["errors"][:3],
        )
    return result


def build_daily_bar_sync_background_tasks(config: Any) -> List[Dict[str, Any]]:
    """Register the daily-bar backfill task; only meaningful in ``--schedule`` mode."""

    def _sync_task() -> None:
        run_daily_bar_sync_once(config=config)

    return [
        {
            "task": _sync_task,
            "interval_seconds": SYNC_INTERVAL_SECONDS,
            "run_immediately": True,
            "name": "daily_bar_sync",
        }
    ]


__all__ = [
    "build_daily_bar_sync_background_tasks",
    "run_daily_bar_sync_once",
    "SYNC_INTERVAL_SECONDS",
]
