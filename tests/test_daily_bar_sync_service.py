# -*- coding: utf-8 -*-
"""The whole-market daily-bar sync must run on every scheduler tick, safely."""

from __future__ import annotations

from datetime import datetime

from src.services import daily_bar_sync_service as service


def _summary(inserted=0, statuses=None, errors=None):
    days = [{"date": day, "status": status} for day, status in (statuses or {}).items()]
    return {
        "target_date": "2026-12-11",
        "inserted_rows": inserted,
        "inserted_adj_rows": inserted,
        "days": days,
        "errors": errors or [],
    }


def test_nothing_to_do_is_a_quiet_noop():
    calls = []

    def fake_sync(**kwargs):
        calls.append(kwargs)
        return _summary(statuses={"2026-12-11": "skipped_complete"})

    result = service.run_daily_bar_sync_once(sync_func=fake_sync, now=datetime(2026, 12, 11, 19, 0))

    assert calls, "sync must still be invoked so late sessions get retried"
    assert result["status"] == "ok"
    assert result["inserted_rows"] == 0
    assert result["pending_sessions"] == {}


def test_missing_session_is_reported_after_insert():
    result = service.run_daily_bar_sync_once(
        sync_func=lambda **kwargs: _summary(
            inserted=5579, statuses={"2026-12-11": "synced"}
        ),
        now=datetime(2026, 12, 11, 19, 0),
    )

    assert result["status"] == "ok"
    assert result["inserted_rows"] == 5579
    assert result["sessions"] == {"2026-12-11": "synced"}
    assert result["pending_sessions"] == {}


def test_unpublished_session_stays_pending():
    result = service.run_daily_bar_sync_once(
        sync_func=lambda **kwargs: _summary(
            statuses={"2026-12-11": "upstream_not_published"}
        ),
        now=datetime(2026, 12, 11, 17, 35),
    )

    assert result["pending_sessions"] == {"2026-12-11": "upstream_not_published"}
    assert result["errors"] == []


def test_sync_failure_never_raises():
    def boom(**kwargs):
        raise RuntimeError("tushare down")

    result = service.run_daily_bar_sync_once(sync_func=boom, now=datetime(2026, 12, 11, 19, 0))

    assert result["status"] == "failed"
    assert "tushare down" in result["error"]


def test_recent_sessions_walk_the_trading_calendar():
    # 2026-12-12 is a Saturday, so the effective session is Friday 12-11.
    sessions = service._recent_sessions(datetime(2026, 12, 12, 10, 0), 3)

    assert sessions[-1] == "2026-12-11"
    assert len(sessions) == 3
    assert all(datetime.fromisoformat(day).weekday() < 5 for day in sessions)


def test_background_task_is_registered_with_immediate_run():
    tasks = service.build_daily_bar_sync_background_tasks(object())

    assert len(tasks) == 1
    assert tasks[0]["name"] == "daily_bar_sync"
    assert tasks[0]["run_immediately"] is True
    assert tasks[0]["interval_seconds"] == service.SYNC_INTERVAL_SECONDS
