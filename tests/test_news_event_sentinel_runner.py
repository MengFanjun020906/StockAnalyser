# -*- coding: utf-8 -*-
"""独立消息哨兵进程：单轮执行、循环次数与间隔上限。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from scripts import run_news_event_sentinel as runner


class _FakeSentinel:
    def __init__(self, result=None) -> None:
        self.calls = 0
        self.result = result or {"status": "ok", "triggered": 1}

    def run_once(self):
        self.calls += 1
        return dict(self.result)


def _config(minutes: int = 10):
    return SimpleNamespace(news_event_sentinel_interval_minutes=minutes)


def test_run_once_executes_one_round(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "get_config", lambda: _config())
    sentinel = _FakeSentinel()

    assert runner.run(once=True, sentinel=sentinel) == 0
    assert sentinel.calls == 1


def test_run_loop_stops_at_max_iterations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "get_config", lambda: _config())
    sentinel = _FakeSentinel()
    sleeps = []

    assert runner.run(sentinel=sentinel, max_iterations=3, sleep=sleeps.append) == 0
    assert sentinel.calls == 3
    assert len(sleeps) == 2


def test_interval_is_clamped_to_5_120_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_STOP", False)
    assert runner._interval_seconds(_config(1)) == 5 * 60
    assert runner._interval_seconds(_config(999)) == 120 * 60


def test_first_poll_at_open_even_when_last_skip_was_at_0758():
    from datetime import datetime
    now = datetime(2026, 12, 29, 7, 58, 30)
    assert runner._next_sleep(1800, "08:00-02:30", now) == 90
    assert runner._next_sleep(1800, "09:00-17:00", now) == 1800
