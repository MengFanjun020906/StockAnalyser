"""Recompute post-trade reports from closed sessions, independent of web traffic."""
from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

from src.backtest.calendar import CnTradingCalendar, SHANGHAI
from src.services.review_files import read_state, state_path, write_review_rows

logger = logging.getLogger(__name__)


def _ready_session(now: datetime, calendar: CnTradingCalendar) -> date | None:
    from sqlalchemy import func, select
    from scripts.sync_main_db_daily import FULL_DAY_THRESHOLD
    from src.storage import DatabaseManager, StockDaily

    target = calendar.previous_session(now.date(), include_self=now.time() >= time(15, 30))
    with DatabaseManager.get_instance().get_session() as db:
        count = db.scalar(select(func.count()).select_from(StockDaily).where(StockDaily.date == target))
    return target if count >= FULL_DAY_THRESHOLD else None


def _seed_reviews(session: date, calendar: CnTradingCalendar) -> dict:
    from src.backtest.factor_eval.data import TushareEvaluationSource, default_benchmark_cache_dir, load_benchmark_series
    from src.services.seed_pool_quality_service import (
        BENCHMARK_CODE, SeedPoolEvaluationPreconditionError, SeedPoolQualityService,
    )

    service = SeedPoolQualityService()
    updated = pending = 0
    for row in service.repo.list_dates(limit=200):
        seed = date.fromisoformat(row["seed_date"])
        if seed >= session:
            continue
        if not service.repo.list_items_requiring_evaluation(seed_date=seed, limit=1):
            continue
        try:
            # A gap in the index cache must not turn T+2 into T+1.
            days = calendar.sessions(seed + timedelta(days=1), min(seed + timedelta(days=14), session))
            if not days:
                continue
            expected = days[0]
            basis = calendar.previous_session(seed, include_self=True)
            bars = load_benchmark_series(BENCHMARK_CODE, basis, expected, allow_fetch=False).bars
            if basis not in bars or expected not in bars:
                # Same dedicated index_daily cache used by daily_run.sh.
                TushareEvaluationSource(cache_dir=default_benchmark_cache_dir()).load_benchmark(
                    BENCHMARK_CODE, basis.strftime("%Y%m%d"), expected.strftime("%Y%m%d"),
                )
                bars = load_benchmark_series(BENCHMARK_CODE, basis, expected, allow_fetch=False).bars
            if basis not in bars or expected not in bars:
                pending += 1
                continue
            result = service.evaluate_seed_date(
                seed, pending_only=True, expected_session=expected, limit=1000,
            )
            updated += result["updated"]
            pending += int(bool(result["failed"]))
        except SeedPoolEvaluationPreconditionError as exc:
            logger.info("[AutoReview] seed=%s pending=%s", seed, exc.error)
            pending += 1
        except Exception as exc:
            logger.warning("[AutoReview] seed=%s error=%s", seed, type(exc).__name__)
            pending += 1
    return {"updated": updated, "pending_dates": pending, "status": "pending" if pending else "ok"}


def _rebuild(stage: str, session: date) -> dict:
    from src.repositories.stock_repo import StockRepository
    from src.services.agent_entry_execution_backtest_service import AgentEntryExecutionBacktestService
    from src.services.agent_verdict_review_service import AgentVerdictReviewService

    repo = StockRepository(as_of=session)
    if stage == "verdict":
        service = AgentVerdictReviewService(stock_repo=repo)
        build, write = service.build_reviews, service.write_reviews
    else:
        service = AgentEntryExecutionBacktestService(stock_repo=repo)
        build, write = service.build_backtests, service.write_backtests
    # Scan the complete archive. A rolling trace limit drops old 30-day samples.
    rows = build()
    path = service.default_output_path()
    if not rows and path.exists() and path.stat().st_size:
        raise ValueError("Empty review would replace existing history")
    result = write(rows)
    return {"status": "ok", "rows": result.review_count}


def _history(session: date) -> dict:
    from src.services.backtest_service import BacktestService

    result = BacktestService().run_backtest(as_of=session, force=False)
    return {**result, "status": "pending" if result["errors"] else "ok"}


def _news_reviews(config, session: date) -> dict:
    from src.repositories.news_signal_repo import NewsSignalRepository
    from src.services.news_signal_outcome_service import settle_news_event_outcomes

    result = settle_news_event_outcomes(
        as_of=session,
        benchmark=config.news_signal_outcome_benchmark,
        horizons=config.news_signal_outcome_horizons,
        cost_bps=config.news_signal_outcome_cost_bps,
    )
    reasons = result["unavailable_reasons"]
    # A horizon that has not elapsed yet is expected. Missing market data
    # may arrive later today, so retry those rows with the normal backoff.
    retry = any(reasons.get(k) for k in (
        "calendar_unavailable", "benchmark_bar_missing", "benchmark_unavailable", "adj_factor_missing",
    ))
    repo = NewsSignalRepository()
    result["prior_mentions_added"] = repo.link_preexisting_mentions(session)
    result["seed_projection"] = repo.refresh_outcomes_from_seed_evaluations()
    return {**result, "status": "pending" if retry else "ok"}


def _sync_minutes(session: date) -> dict:
    # Isolate the vendor's process-global socket and put a deadline on the entire sync.
    proc = subprocess.run(
        [sys.executable, "-m", __name__, session.isoformat()],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=900, check=True,
    )
    return json.loads(proc.stdout.splitlines()[-1])


def _minute_worker(session: date) -> None:
    from src.services.agent_entry_minute_data_service import AgentEntryMinuteDataService

    result = AgentEntryMinuteDataService().sync_for_latest_reports(
        current_date=session, incremental=True, closed_sessions_only=True,
    )
    missing = sum(item["status"] in {"empty", "partial"} for item in result.items)
    print(json.dumps({
        "status": "pending" if result.failed_symbols or missing else "ok",
        "symbols": result.symbol_count, "failed": result.failed_symbols,
        "unsupported": result.skipped_symbols,
        "incomplete": missing, "written": result.written_rows,
    }))


def run_post_reviews(config, *, now: datetime | None = None, path: Path | None = None) -> dict:
    """Checkpoint each job separately. A failed feed never invalidates completed jobs."""
    moment = now or datetime.now(SHANGHAI)
    if moment.tzinfo:
        moment = moment.astimezone(SHANGHAI)
    calendar = CnTradingCalendar(allow_fallback=False)
    if calendar.fallback_used:
        return {"status": "calendar_unavailable"}
    path = path or state_path()
    previous = read_state(path)
    session = _ready_session(moment, calendar)
    if not session and previous.get("session") and moment.time() >= time(15, 30):
        # While today's feed is pending, finish outstanding work on the last
        # verified session only. Never roll a newer checkpoint backwards.
        prior = _ready_session(moment.replace(hour=0, minute=0), calendar)
        if prior and previous["session"] == prior.isoformat():
            session = prior
    if not session:
        return {"status": "waiting_daily_bars"}
    if previous.get("session") != session.isoformat():
        previous = {"session": session.isoformat(), "steps": {}}
    steps = previous["steps"]
    if steps.get("minute", {}).get("failed") and "unsupported" not in steps["minute"]:
        steps.pop("minute")
    # Invalidate only the selection-only snapshot when upgrading mid-session.
    if previous.get("verdict_version") != 2:
        steps.pop("verdict", None)
        previous["verdict_version"] = 2

    def run(name, callback):
        step = steps.get(name, {})
        if step.get("status") == "ok" or step.get("retry_after", "") > moment.isoformat():
            return
        try:
            result = callback()
        except Exception as exc:
            result = {"status": "failed", "error": type(exc).__name__}
        attempts = step.get("attempts", 0) + 1
        if result["status"] != "ok":
            delay = (30, 60, 120, 360)[min(attempts - 1, 3)]
            result["retry_after"] = (moment + timedelta(minutes=delay)).isoformat()
        steps[name] = dict(result, attempts=attempts, checked_at=moment.isoformat())
        if name == "minute" and result.get("written"):
            # Persist invalidation together with the sync checkpoint, even on restart.
            steps.pop("entry", None)
        write_review_rows(path, [previous])
        logger.info("[AutoReview] session=%s task=%s result=%s", session, name, result)

    run("verdict", lambda: _rebuild("verdict", session))
    run("seed", lambda: _seed_reviews(session, calendar))
    if getattr(config, "news_signal_outcome_settlement_enabled", False):
        run("news", lambda: _news_reviews(config, session))
    # The daily selection branch bypasses run_full_analysis and its legacy auto-backtest.
    if getattr(config, "agent_daily_selection_enabled", False):
        run("history", lambda: _history(session))
    run("minute", lambda: _sync_minutes(session))
    run("entry", lambda: _rebuild("entry", session))
    return previous


def build_post_review_background_tasks(config) -> list[dict]:
    if not getattr(config, "backtest_enabled", False):
        return []
    return [{
        "name": "post_trade_reviews", "interval_seconds": 1800, "run_immediately": True,
        "task": lambda: run_post_reviews(config),
    }]


if __name__ == "__main__":
    _minute_worker(date.fromisoformat(sys.argv[1]))
