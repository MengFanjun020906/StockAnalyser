# -*- coding: utf-8 -*-
"""Tests for the daily stock-selection scheduler service."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from src.agent.executor import AgentResult
from src.services import daily_selection_service


class _FakeNotifier:
    def __init__(self) -> None:
        self.messages = []

    def send(self, content: str, **kwargs) -> bool:
        self.messages.append(content)
        return True


class _FakeExecutor:
    def __init__(self, result: AgentResult) -> None:
        self.result = result
        self.calls = []

    def chat(self, message: str, session_id: str, context=None):
        self.calls.append({"message": message, "session_id": session_id, "context": context})
        return self.result


def _config(**overrides):
    values = {
        "agent_daily_selection_enabled": True,
        "agent_daily_selection_task": "",
        "agent_daily_selection_notify": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _patch_executor(monkeypatch, executor):
    monkeypatch.setattr("src.agent.factory.build_agent_executor", lambda config: executor)


def test_daily_selection_disabled_returns_disabled(monkeypatch):
    def _fail(*args, **kwargs):
        raise AssertionError("executor should not be built when disabled")

    monkeypatch.setattr("src.agent.factory.build_agent_executor", _fail)
    result = daily_selection_service.run_daily_stock_selection(
        config=_config(agent_daily_selection_enabled=False),
        now=datetime(2026, 12, 3, 18, 0),
    )
    assert result["status"] == "disabled"


def test_daily_selection_skips_non_trading_day(monkeypatch):
    def _fail(*args, **kwargs):
        raise AssertionError("executor should not be built on a non-trading day")

    monkeypatch.setattr("src.agent.factory.build_agent_executor", _fail)
    result = daily_selection_service.run_daily_stock_selection(
        config=_config(),
        now=datetime(2026, 12, 5, 18, 0),  # Saturday
    )
    assert result["status"] == "skipped"
    assert result["reason"] == "non_trading_day"


def test_daily_selection_success_notifies_and_uses_watchlist_context(monkeypatch):
    executor = _FakeExecutor(
        AgentResult(
            success=True,
            stock_selection={"final_markdown": "# 候选池\n\n- 000001 平安银行"},
        )
    )
    _patch_executor(monkeypatch, executor)
    notifier = _FakeNotifier()

    result = daily_selection_service.run_daily_stock_selection(
        config=_config(),
        now=datetime(2026, 12, 3, 18, 0),
        notifier=notifier,
    )

    assert result["status"] == "ok"
    assert result["notified"] is True
    assert len(executor.calls) == 1
    context = executor.calls[0]["context"]["agent_user_context"]
    assert context["report"]["intent"] == "watchlist_scan"
    assert context["report"]["analysis_mode"] == "planning_execute"
    assert "每日自动选股（2026-12-03）" in notifier.messages[0]
    assert "000001 平安银行" in notifier.messages[0]


def test_daily_selection_failure_notifies_error(monkeypatch):
    executor = _FakeExecutor(AgentResult(success=False, error="selection boom"))
    _patch_executor(monkeypatch, executor)
    notifier = _FakeNotifier()

    result = daily_selection_service.run_daily_stock_selection(
        config=_config(),
        now=datetime(2026, 12, 3, 18, 0),
        notifier=notifier,
    )

    assert result["status"] == "failed"
    assert "selection boom" in result["error"]
    assert "每日自动选股失败" in notifier.messages[0]


def test_daily_selection_respects_no_notify(monkeypatch):
    executor = _FakeExecutor(
        AgentResult(success=True, stock_selection={"final_markdown": "# 候选池"})
    )
    _patch_executor(monkeypatch, executor)
    notifier = _FakeNotifier()

    result = daily_selection_service.run_daily_stock_selection(
        config=_config(),
        now=datetime(2026, 12, 3, 18, 0),
        notifier=notifier,
        notify=False,
    )

    assert result["status"] == "ok"
    assert result["notified"] is False
    assert notifier.messages == []
