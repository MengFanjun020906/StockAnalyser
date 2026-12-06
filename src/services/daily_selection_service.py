# -*- coding: utf-8 -*-
"""Daily stock-selection runner used by ``main.py --schedule``.

This service is intentionally thin: it builds a synthetic ``watchlist_scan``
context, delegates the actual work to the existing Agent selection pipeline,
and pushes the resulting markdown through the existing notification service.
It does not alter selection thresholds, scoring, or prompts.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Dict, Optional

from src.backtest.calendar import CnTradingCalendar
from src.config import get_config
from src.schemas.agent_context import (
    AgentUserContext,
    InvestorProfile,
    ReportContext,
)

logger = logging.getLogger(__name__)

DEFAULT_DAILY_SELECTION_TASK = (
    "从A股市场筛选今天值得关注的候选股票，构建候选池，给出交易计划并说明主要风险。"
)


def _is_trading_day(day: date) -> bool:
    try:
        return bool(CnTradingCalendar(allow_fallback=True).is_session(day))
    except Exception as exc:  # pragma: no cover - calendar should not break the scheduler
        logger.warning("[DailySelection] 交易日历校验失败，按工作日兜底: %s", exc)
        return day.weekday() < 5


def _build_context(task: str) -> AgentUserContext:
    return AgentUserContext(
        investor=InvestorProfile(
            risk_preference="balanced",
            trading_horizon="swing",
            preferred_markets=["cn"],
        ),
        report=ReportContext(
            intent="watchlist_scan",
            analysis_mode="planning_execute",
            target_symbols=[],
            include_watchlist_ranking=True,
            user_prompt=task,
        ),
        metadata={"source": "daily_scheduler"},
    )


def run_daily_stock_selection(
    *,
    config: Any = None,
    now: Optional[datetime] = None,
    notifier: Any = None,
    notify: Optional[bool] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Run one daily selection pass and notify Feishu when configured.

    Returns a small status payload so the scheduler can log the outcome without
    depending on Agent internals.
    """
    config = config or get_config()
    if not bool(getattr(config, "agent_daily_selection_enabled", False)):
        return {"status": "disabled", "reason": "agent_daily_selection_disabled"}

    moment = now or datetime.now()
    if not _is_trading_day(moment.date()):
        return {"status": "skipped", "reason": "non_trading_day", "date": moment.date().isoformat()}
    if dry_run:
        return {"status": "skipped", "reason": "dry_run", "date": moment.date().isoformat()}

    task = (
        str(getattr(config, "agent_daily_selection_task", "") or "").strip()
        or DEFAULT_DAILY_SELECTION_TASK
    )
    session_id = f"daily-selection-{moment.date().isoformat()}"
    context = {
        "session_id": session_id,
        "agent_user_context": _build_context(task).model_dump(),
    }

    try:
        from src.agent.factory import build_agent_executor

        executor = build_agent_executor(config)
        result = executor.chat(message=task, session_id=session_id, context=context)
    except Exception as exc:
        logger.warning("[DailySelection] 选股执行异常: %s", exc, exc_info=True)
        return {
            "status": "failed",
            "date": moment.date().isoformat(),
            "session_id": session_id,
            "error": f"{type(exc).__name__}: {exc}",
        }

    selection = getattr(result, "stock_selection", None) or {}
    markdown = str(selection.get("final_markdown") or getattr(result, "content", "") or "").strip()
    success = bool(getattr(result, "success", False) and markdown)
    if not success:
        error = str(getattr(result, "error", "") or "selection returned no report")
        logger.warning("[DailySelection] 选股未产出报告: %s", error)
        if notify is not False and bool(getattr(config, "agent_daily_selection_notify", True)):
            _send_notification(notifier, f"每日自动选股失败：{error[:300]}")
        return {
            "status": "failed",
            "date": moment.date().isoformat(),
            "session_id": session_id,
            "error": error,
        }

    notified = False
    if notify is not False and bool(getattr(config, "agent_daily_selection_notify", True)):
        notified = _send_notification(
            notifier,
            f"# 每日自动选股（{moment.date().isoformat()}）\n\n{markdown}",
        )

    logger.info(
        "[DailySelection] 完成 date=%s chars=%s notified=%s",
        moment.date().isoformat(),
        len(markdown),
        notified,
    )
    return {
        "status": "ok",
        "date": moment.date().isoformat(),
        "session_id": session_id,
        "chars": len(markdown),
        "notified": notified,
    }


def _send_notification(notifier: Any, content: str) -> bool:
    if not content.strip():
        return False
    try:
        service = notifier
        if service is None:
            from src.notification import NotificationService

            service = NotificationService()
        return bool(service.send(content, email_send_to_all=True))
    except Exception as exc:  # pragma: no cover - notification must not break the scheduler
        logger.warning("[DailySelection] 飞书推送失败: %s", exc, exc_info=True)
        return False


__all__ = ["DEFAULT_DAILY_SELECTION_TASK", "run_daily_stock_selection"]
