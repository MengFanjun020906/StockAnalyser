# -*- coding: utf-8 -*-
"""Daily stock-selection runner used by ``main.py --schedule``.

This service is intentionally thin: it builds a synthetic ``watchlist_scan``
context, delegates the actual work to the existing Agent selection pipeline,
and pushes the resulting markdown through the existing notification service.
It does not alter selection thresholds, scoring, or prompts.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time
from typing import Any, Dict, Optional

from src.backtest.calendar import CnTradingCalendar, as_shanghai_naive
from src.config import get_config
from src.schemas.agent_context import (
    AccountContext,
    AgentUserContext,
    PositionContext,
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


def _scheduled_context(task: str, config: Any, moment: datetime) -> AgentUserContext:
    context = _build_context(task)
    if not getattr(config, "agent_paper_trading_enabled", False):
        return context
    from src.agent.paper_trading.conditional import adjacent_session
    from src.agent.paper_trading.store import selection_snapshot

    try:
        moment = as_shanghai_naive(moment)
        session = moment.date()
        before_open = moment.time() < time(9, 30)
        basis = adjacent_session(session, previous=True) if before_open else session
        target = session if before_open else adjacent_session(session, previous=False)
        snapshot = selection_snapshot(config, basis)
        equity = snapshot["total_equity"]
        positions = []
        for row in snapshot["positions"]:
            value = row["quantity"] * row["last_price"] if row["last_price"] is not None else None
            positions.append(PositionContext(
                symbol=row["symbol"], quantity=row["quantity"], avg_cost=row["avg_price"],
                last_price=row["last_price"], market_value=value,
                position_pct=100 * value / equity if equity and value is not None else None,
            ))
        context.accounts = [AccountContext(
            account_name="严格模拟盘（虚拟资金）", available_cash=snapshot["available_cash"],
            total_equity=equity, total_market_value=snapshot["total_market_value"],
        )]
        context.positions = positions
        cap = float(getattr(config, "agent_paper_trading_position_cap_pct", 0))
        budget = float(getattr(config, "agent_paper_trading_max_position_pct", 20))
        context.metadata.update(
            paper_book="A", paper_as_of=snapshot["as_of"], paper_basis=basis.isoformat(),
            paper_session=target.isoformat() if before_open or moment.time() >= time(15) else None,
            paper_cap_pct=min(budget, cap) if cap > 0 else budget,
        )
    except Exception as exc:
        logger.warning("[DailySelection] 模拟账本不可用，仅保留研究计划 (%s)", type(exc).__name__)
        context.accounts, context.positions = [], []
        context.metadata.update(paper_book="A")
    return context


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
    # ``trace-`` keeps the run listable by the Web 链路追踪 page.
    session_id = f"trace-daily-selection-{moment.date().isoformat()}"
    context = {
        "session_id": session_id,
        "agent_user_context": _scheduled_context(task, config, moment).model_dump(),
    }

    from src.agent.trace_artifacts import ScheduledTraceWriter

    trace = ScheduledTraceWriter(
        session_id=session_id,
        message=task,
        config=config,
        source="daily_selection",
    )
    trace.start()

    try:
        from src.agent.factory import build_agent_executor

        executor = build_agent_executor(config)
        result = executor.chat(message=task, session_id=session_id, context=context)
    except Exception as exc:
        logger.warning("[DailySelection] 选股执行异常: %s", exc, exc_info=True)
        trace.finish(success=False, error=f"{type(exc).__name__}: {exc}")
        return {
            "status": "failed",
            "date": moment.date().isoformat(),
            "session_id": session_id,
            "trace_dir": str(trace.path) if trace.path else "",
            "error": f"{type(exc).__name__}: {exc}",
        }

    selection = getattr(result, "stock_selection", None) or {}
    markdown = str(selection.get("final_markdown") or getattr(result, "content", "") or "").strip()
    success = bool(getattr(result, "success", False) and markdown)
    if not success:
        error = str(getattr(result, "error", "") or "selection returned no report")
        logger.warning("[DailySelection] 选股未产出报告: %s", error)
        trace.finish(
            success=False,
            content=markdown or f"# 每日自动选股失败\n\n{error}",
            stock_selection=selection if isinstance(selection, dict) else None,
            error=error,
            provider=str(getattr(result, "provider", "") or ""),
            model=str(getattr(result, "model", "") or ""),
            total_steps=int(getattr(result, "total_steps", 0) or 0),
            total_tokens=int(getattr(result, "total_tokens", 0) or 0),
        )
        if notify is not False and bool(getattr(config, "agent_daily_selection_notify", True)):
            _send_notification(notifier, f"每日自动选股失败：{error[:300]}")
        return {
            "status": "failed",
            "date": moment.date().isoformat(),
            "session_id": session_id,
            "trace_dir": str(trace.path) if trace.path else "",
            "error": error,
        }

    notified = False
    if notify is not False and bool(getattr(config, "agent_daily_selection_notify", True)):
        notified = _send_notification(
            notifier,
            f"# 每日自动选股（{moment.date().isoformat()}）\n\n{markdown}",
        )

    # The scheduled run has no chat surface, so persist the report locally:
    # a broken notification channel must not make the daily report disappear.
    report_path = _save_report(markdown, moment.date())
    trace.finish(
        success=True,
        content=markdown,
        stock_selection=selection if isinstance(selection, dict) else None,
        provider=str(getattr(result, "provider", "") or ""),
        model=str(getattr(result, "model", "") or ""),
        total_steps=int(getattr(result, "total_steps", 0) or 0),
        total_tokens=int(getattr(result, "total_tokens", 0) or 0),
    )

    logger.info(
        "[DailySelection] 完成 date=%s chars=%s notified=%s report=%s trace=%s",
        moment.date().isoformat(),
        len(markdown),
        notified,
        report_path or "未落盘",
        trace.path or "未落盘",
    )
    if not notified and notify is not False and bool(
        getattr(config, "agent_daily_selection_notify", True)
    ):
        logger.warning(
            "[DailySelection] 报告未推送成功，已保存到 %s（请检查飞书/通知渠道配置）",
            report_path or "reports/",
        )
    return {
        "status": "ok",
        "date": moment.date().isoformat(),
        "session_id": session_id,
        "chars": len(markdown),
        "notified": notified,
        "report_path": report_path,
        "trace_dir": str(trace.path) if trace.path else "",
    }


def _report_dir():
    from pathlib import Path

    return Path(__file__).resolve().parents[2] / "reports"


def _save_report(markdown: str, day: Any) -> str:
    """Persist the daily selection report under ``reports/``; never raise."""

    try:
        target_dir = _report_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        path = target_dir / f"daily_selection_{day.strftime('%Y%m%d')}.md"
        path.write_text(markdown, encoding="utf-8")
        return str(path)
    except Exception as exc:  # pragma: no cover - report persistence must not break the scheduler
        logger.warning("[DailySelection] 报告落盘失败: %s", exc, exc_info=True)
        return ""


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
