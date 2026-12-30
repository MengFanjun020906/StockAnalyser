from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.backtest.calendar import CnTradingCalendar
from src.services import post_review_scheduler as jobs
from src.services.review_files import read_state, review_metadata, write_review_rows

DAY = date(2026, 12, 18)
BEFORE_CLOSE = datetime(2026, 12, 21, 15, 29)
CONFIG = SimpleNamespace(backtest_enabled=True, agent_daily_selection_enabled=True)


def test_baostock_skips_new_beijing_codes():
    from src.services.agent_entry_minute_data_service import _is_supported_baostock_stock

    assert not _is_supported_baostock_stock("920748.BJ")
    assert _is_supported_baostock_stock("600519.SH")


def test_pending_today_only_resumes_verified_previous_session(tmp_path, monkeypatch):
    path = tmp_path / "automatic_reviews.json"
    steps = {name: {"status": "ok"} for name in ("entry", "verdict", "history", "seed")}
    steps["minute"] = {"failed": 1, "status": "pending", "retry_after": "2099"}
    write_review_rows(path, [{"session": DAY.isoformat(), "steps": steps, "verdict_version": 2}])
    monkeypatch.setattr(jobs, "_ready_session", lambda now, _: DAY if not now.hour else None)
    sync = Mock(return_value={"status": "ok", "unsupported": 1, "written": 0})
    monkeypatch.setattr(jobs, "_sync_minutes", sync)
    now = BEFORE_CLOSE.replace(hour=16)
    assert jobs.run_post_reviews(CONFIG, now=now, path=path)["session"] == DAY.isoformat()
    write_review_rows(path, [{"session": "2026-12-21", "steps": {}}])
    assert jobs.run_post_reviews(CONFIG, now=now, path=path)["status"] == "waiting_daily_bars"
    sync.assert_called_once_with(DAY)


def test_morning_cache_does_not_mark_whole_session_complete():
    from src.services.agent_entry_minute_data_service import _coverage_end_date

    partial = {"max_datetime": "2026-12-18T11:30:00"}
    assert _coverage_end_date(partial) == DAY
    assert _coverage_end_date(partial, closed_sessions_only=True) == DAY - timedelta(days=1)
    assert _coverage_end_date({"max_datetime": "2026-12-18T15:00:00"}, closed_sessions_only=True) == DAY


def test_registration_and_market_close_gate(monkeypatch):
    from src.storage import DatabaseManager

    assert jobs.build_post_review_background_tasks(SimpleNamespace(backtest_enabled=False)) == []
    task, = jobs.build_post_review_background_tasks(CONFIG)
    assert task["run_immediately"] and task["interval_seconds"] == 1800
    calendar = CnTradingCalendar(allow_fallback=False)
    db = Mock()
    from contextlib import nullcontext
    monkeypatch.setattr(DatabaseManager, "get_instance", lambda: SimpleNamespace(get_session=lambda: nullcontext(db)))
    db.scalar.return_value = 5100
    assert jobs._ready_session(BEFORE_CLOSE, calendar) == DAY
    assert jobs._ready_session(datetime(2026, 12, 20, 16), calendar) == DAY
    assert jobs._ready_session(BEFORE_CLOSE + timedelta(minutes=1), calendar) == date(2026, 12, 21)
    db.scalar.return_value = 20
    assert jobs._ready_session(datetime(2026, 12, 21, 18), calendar) is None


def test_retries_only_failed_stages_and_refreshes_entry_after_sync(tmp_path, monkeypatch):
    path = tmp_path / "automatic_reviews.json"
    monkeypatch.setattr(jobs, "_ready_session", lambda *_: DAY)
    build = Mock(return_value={"status": "ok", "rows": 5})
    seed = Mock(side_effect=[RuntimeError("private"), {"status": "ok"}])
    minute = Mock(side_effect=[{"status": "pending", "written": 0}, {"status": "ok", "written": 42}])
    history = Mock(return_value={"status": "ok"})
    for name, func in (("_rebuild", build), ("_seed_reviews", seed), ("_sync_minutes", minute), ("_history", history)):
        monkeypatch.setattr(jobs, name, func)

    def run(minutes):
        return jobs.run_post_reviews(CONFIG, now=BEFORE_CLOSE + timedelta(minutes=minutes), path=path)

    assert run(0)["steps"]["seed"]["status"] == "failed"
    assert "private" not in path.read_text()
    assert review_metadata(tmp_path / "x.jsonl", "entry")["auto_status"] == "minute_pending"
    run(15)
    assert build.call_count == 2 and seed.call_count == 1
    run(30)
    assert read_state(path)["steps"]["seed"]["status"] == "ok"
    assert review_metadata(tmp_path / "x.jsonl", "entry")["auto_status"] == "ok"
    run(90)
    assert [c.args[0] for c in build.call_args_list] == ["verdict", "entry", "entry"]
    assert seed.call_count == minute.call_count == 2 and history.call_count == 1
    monkeypatch.setattr(jobs, "_ready_session", lambda *_: date(2026, 12, 21))
    seed.side_effect = minute.side_effect = None
    seed.return_value = minute.return_value = {"status": "ok"}
    assert run(120)["session"] == "2026-12-21"
    assert history.call_count == 2 and build.call_count == 5


def test_news_enabled_after_close_only_retries_pending_job(tmp_path, monkeypatch):
    path = tmp_path / "automatic_reviews.json"
    steps = {name: {"status": "ok"} for name in ("entry", "minute", "verdict", "history", "seed")}
    write_review_rows(path, [{"session": DAY.isoformat(), "steps": steps, "verdict_version": 2}])
    monkeypatch.setattr(jobs, "_ready_session", lambda *_: DAY)
    news = Mock(side_effect=[{"status": "pending"}, {"status": "ok"}])
    monkeypatch.setattr(jobs, "_news_reviews", news)
    jobs.run_post_reviews(CONFIG, now=BEFORE_CLOSE, path=path)
    news.assert_not_called()
    cfg = SimpleNamespace(news_signal_outcome_settlement_enabled=True)
    for mins in (0, 10, 30, 90):
        jobs.run_post_reviews(cfg, now=BEFORE_CLOSE + timedelta(minutes=mins), path=path)
    assert news.call_count == 2 and read_state(path)["steps"]["news"]["status"] == "ok"


def test_upgrade_rebuilds_only_outdated_verdict_once(tmp_path, monkeypatch):
    path = tmp_path / "automatic_reviews.json"
    steps = {name: {"status": "ok"} for name in ("entry", "minute", "verdict", "history", "seed")}
    write_review_rows(path, [{"session": DAY.isoformat(), "steps": steps}])
    monkeypatch.setattr(jobs, "_ready_session", lambda *_: DAY)
    build = Mock(return_value={"status": "ok", "rows": 27})
    monkeypatch.setattr(jobs, "_rebuild", build)
    for _ in range(2):
        state = jobs.run_post_reviews(CONFIG, now=BEFORE_CLOSE, path=path)
        assert state["steps"]["verdict"]["rows"] == 27
    build.assert_called_once_with("verdict", DAY)


def test_seed_uses_exact_next_session_and_retries_index_gap(monkeypatch):
    from src.backtest.factor_eval import data
    from src.services import seed_pool_quality_service as seed

    service = Mock()
    service.repo.list_dates.return_value = [
        {"seed_date": "2026-12-20"}, {"seed_date": "2026-12-18"}, {"seed_date": "2026-12-17"},
    ]
    service.evaluate_seed_date.return_value = {"updated": 3, "failed": 0}
    monkeypatch.setattr(seed, "SeedPoolQualityService", lambda: service)
    loader = Mock(return_value=SimpleNamespace(bars={date(2026, 12, 17): {}, DAY: {}}))
    monkeypatch.setattr(data, "load_benchmark_series", loader)
    source = Mock()
    monkeypatch.setattr(data, "TushareEvaluationSource", source)
    calendar = CnTradingCalendar(allow_fallback=False)
    assert jobs._seed_reviews(DAY, calendar)["updated"] == 3
    service.evaluate_seed_date.assert_called_once_with(
        date(2026, 12, 17), expected_session=DAY, pending_only=True, limit=1000,
    )
    source.assert_not_called()
    result = jobs._seed_reviews(date(2026, 12, 21), calendar)
    assert result["pending_dates"] == 2
    assert service.evaluate_seed_date.call_count == 2


def test_no_empty_overwrite_and_interrupted_write_preserves_previous_snapshot(tmp_path, monkeypatch):
    path = tmp_path / "reviews.jsonl"
    write_review_rows(path, [{"symbol": "600001"}])
    original = path.read_bytes()
    service = Mock()
    service.default_output_path.return_value = path
    service.build_reviews.return_value = []
    monkeypatch.setattr("src.repositories.stock_repo.StockRepository", Mock())
    monkeypatch.setattr("src.services.agent_verdict_review_service.AgentVerdictReviewService", Mock(return_value=service))
    with pytest.raises(ValueError):
        jobs._rebuild("verdict", DAY)
    service.write_reviews.assert_not_called()

    def interrupted():
        yield {"symbol": "600002"}
        raise IOError

    with pytest.raises(IOError):
        write_review_rows(path, interrupted())
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
