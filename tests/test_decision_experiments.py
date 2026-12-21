import json
import sqlite3
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal

import pytest

from scripts import decision_experiments as experiment
from scripts import selection_alpha_replay as replay
from src.agent.paper_trading.featured import signals
from src.backtest.selection_experiments import LIMITS, execution_arms, paired, score_arms, screening


def write(root, name, obj):
    (root / name).write_text(json.dumps(obj), encoding="utf-8")


def save(root, name, finished, focus, **stages):
    folder = root / name
    folder.mkdir()
    write(folder, "summary.json", dict(success=True, finished_at=finished))
    report = dict(featured_picks=focus, judge_decision={"summary": {"final_action": "wait"}})
    write(folder, "stock_selection.json", dict(success=True, final_report_json=report,
                                               selection_context={"stages": stages}))
    return folder


def test_same_open_as_paper_with_inline_only_structured_and_legacy(tmp_path):
    days = [date(2026, 6, d) for d in (5, 8, 9)]
    save(tmp_path, "20260608-080000-a", "2026-06-08T00:15:00Z",
         [{"code": "600001"}, {"code": "600002", "conflict": True},
          {"code": "600003", "signal_valid_until": "2026-06-07"},
          {"code": "600004", "quote_trade_date": "2026-06-08"}],
         candidate_discovery={"full": {"candidates": [{"code": "600001"}, {"code": "600009"}]}})
    save(tmp_path, "20260608-090000-b", "2026-06-08T09:30:00", [{"code": "600005"}])
    conflict = save(tmp_path, "20260608-090000-c", "2026-06-08T09:29:00", [{"code": "600006"}])
    write(conflict, "judge_decision.json", {"summary": {"final_action": "reject"}})
    old = save(tmp_path, "20260607-160000-a", None, None)
    (old / "final.md").write_text("| 首选标的 | 600007 |")
    empty = save(tmp_path, "20260608-080000-empty", "2026-06-08T08:15:00", [])
    (empty / "final.md").write_text("| 首选标的 | 600008 |")
    save(tmp_path, "20260609-150000-d", None, [{"code": "600010"}])
    save(tmp_path, "20260608-150000-e", "invalid date value", [{"code": "600011"}])
    counts, audit = Counter(), []
    records = list(replay.reports(tmp_path, counts, days, audit))
    for previous, day in zip(days, days[1:]):
        assert {c: key for key, stamp, groups in records if stamp == previous for c in groups["featured"]} == (
            signals(tmp_path, previous, day)
        )
    assert {r["entry"] for r in audit if r.get("featured")} == {"2026-06-08", "2026-06-09"}
    assert counts["outside_calendar"] == counts["invalid_report"] == counts["decision_None"] == 1
    assert next(g["pool"] for _, _, g in records if g["pool"]) == {"600001", "600009"}


def candidate(code, technical, news):
    parts = dict.fromkeys(LIMITS, 0)
    parts.update(technical=technical, news_event=news)
    return dict(code=code, score=sum(parts.values()), score_breakdown=parts, screening_result="monitor")


def test_freeze_arms_with_ties_rejects_and_no_hindsight_replacement():
    rows = [candidate("600001", 6, 4), candidate("600002", 3, 7),
            dict(candidate("600003", 24, 10), screening_result="reject")]
    record = dict(scores=rows, entry="2026-06-08", trace="x", status="no_positive_watch_decision")
    arms, error = score_arms(record)
    assert error is None
    assert arms["full"] == arms["equal"] == ["600001", "600002"]
    assert arms["technical"] == ["600002"] and arms["news_event"] == ["600001"]
    result = screening([record], lambda code, _: dict(end="2026-06-09", net_alpha_pp=int(code[-1])))
    assert result["comparisons"]["technical"]["mean_pp"] == -0.5
    assert result["comparisons"]["final_minus_full"]["days"] == 0
    assert screening([record], lambda *_: None)["skipped"]["x"] == "missing_price_or_immature"
    rows[0]["score"] += 1
    assert score_arms(record)[1] == "inconsistent_total"
    rows[0] = candidate("600001", 26, 0)
    assert score_arms(record)[1] == "out_of_range"
    assert score_arms(dict(record, fallback=True))[1] == "fallback"


def test_paired_keeps_unchanged_days_and_downweights_repeated_reports():
    rows = [dict(entry=d, end=d + 1, arms=dict(a=x, b=0), values=dict(a=x, b=0))
            for d, x in [(1, 6), (1, 2), (2, -1), (3, 0)]]
    stats = paired(rows, "a", "b")
    assert stats["changed_days"] == 2
    assert stats["mean_pp"] == 1
    assert stats["nonoverlap_pp"] == 2
    assert stats["without_best_pp"] == -0.5


def test_stop_only_changes_exit_and_respects_next_day_gap():
    bars = [dict(date=d, open=Decimal(o), high=Decimal(115), low=Decimal(80), close=Decimal(110))
            for d, o in [(1, 100), (2, 85)]]
    grid = execution_arms(bars, Decimal(100), Decimal(4), True)
    for k in "BCE":
        stopped = grid[k + "_stop"]
        assert stopped["entry"] == grid[k]["entry"]
        assert stopped["reason"] == "stop" and stopped["exit"] < 85
        assert grid[k]["reason"] == "timeout"


def test_local_index_detects_missing_cn_sessions_only(tmp_path, monkeypatch):
    (tmp_path / "agent_traces").mkdir()
    bars = {date(2026, 6, d): {} for d in (5, 9)}
    monkeypatch.setattr(replay, "load_benchmark_series", lambda *a, **kw: type("Index", (), {"bars": bars}))
    with sqlite3.connect(tmp_path / "stock_analysis.db") as db:
        db.execute("CREATE TABLE stock_daily(code TEXT, date TEXT)")
        db.execute("INSERT INTO stock_daily VALUES('AAPL', '2026-06-08')")
        db.commit()
        assert replay.local_index(tmp_path) == bars
        db.execute("INSERT INTO stock_daily VALUES('000001', '2026-06-08')")
        db.commit()
        with pytest.raises(ValueError, match="2026-06-08"):
            replay.local_index(tmp_path)


def test_offline_archive_to_rendered_report(tmp_path, monkeypatch):
    days = [date(2026, 1, 1) + timedelta(days=i) for i in range(44)]
    index = {day: dict(open=100, close=100) for day in days}
    monkeypatch.setattr(experiment, "local_index", lambda data: index)
    root = tmp_path / "agent_traces"
    root.mkdir()
    rows = [candidate("600001", 10, 0), candidate("600002", 1, 1)]
    save(root, "20260122-090000-trace", "2026-01-22T09:00:00", [{"code": "600001"}],
         candidate_screening={"full": {"shortlist": rows}})
    single = root / "20260121-160000-single"
    single.mkdir()
    write(single, "summary.json", {"success": True})
    write(single, "risk_gate.json", {"risk_gate": {"original_action": "open", "allowed_action": "wait"},
                                     "trade_plan": {"symbol": "600001"}})
    with sqlite3.connect(tmp_path / "stock_analysis.db") as db:
        db.execute("CREATE TABLE stock_daily(code,date,open,high,low,close,volume)")
        db.execute("ATTACH DATABASE ? AS factors", (str(tmp_path / "adj_factors.db"),))
        db.execute("CREATE TABLE factors.stock_adj_factors(code,date,adj_factor)")
        for d in days:
            for c in ("600001", "600002"):
                db.execute("INSERT INTO stock_daily VALUES(?,?,100,114,99,?,1000)",
                           (c, str(d), 105 if c == "600001" else 100))
                db.execute("INSERT INTO factors.stock_adj_factors VALUES(?,?,1)", (c, str(d)))
    result = json.loads(json.dumps(experiment.run(tmp_path), allow_nan=False))
    assert result["ranking"]["2"]["comparisons"]["equal"]["mean_pp"] > 0
    assert result["execution"]["summary"]["C"]["fills"] == 0
    assert result["execution"]["summary"]["B"]["fills"] == 1
    assert result["singles"]["blocked"][0]["entry"] == "2026-01-22"
    assert "最终明确开仓 0 份" in experiment.render(result)


def test_judge_overrides_do_not_leak_into_the_pre_review_baseline(tmp_path):
    save(tmp_path, "20260608-080000-d", "2026-06-08T08:30:00", [{"code": "600001"}],
         portfolio_allocation={"summary": {"portfolio_action": "monitor"}})
    folder = tmp_path / "20260608-080000-d"
    before = dict(type="selection_allocation_done", payload={"summary": {"portfolio_action": "wait"}})
    after = dict(type="selection_judge_done", payload={"summary": {"final_action": "monitor"}})
    assert replay.allocation_before_review(folder, "monitor") is None
    for events, expected in [([after, before], None), ([before, before, after], None), ([before, after], "wait")]:
        (folder / "events.ndjson").write_text("\n".join(map(json.dumps, events)))
        assert replay.allocation_before_review(folder, "monitor") == expected
        assert replay.allocation_before_review(folder, "reject") is None


def test_scheduled_snapshot_without_event_stream_and_no_exposed_cash(tmp_path):
    days = [date(2026, 6, d) for d in (5, 8, 9)]
    root = save(tmp_path, "20260608-080000-trace", "2026-06-08T10:12:00", [{"code": "600001"}])
    selection = replay._read(root / "stock_selection.json")
    selection["allocation_audit"] = dict(version=1, source="pipeline", before_market="open",
                                        after_market="wait", before_review="wait", at="2026-06-08T02:10:00Z")
    selection["selection_context"]["account_summary"] = {"available_cash": 789654321}
    selection["selection_context"]["market_regime"] = {"regime": "risk_off"}
    write(root, "stock_selection.json", selection)
    audit = []
    list(replay.reports(tmp_path, Counter(), days, audit))
    diagnosis = experiment.opening_diagnosis(audit)
    assert audit[0]["before_review"] == "wait"
    assert "789654321" not in json.dumps(audit)
    assert diagnosis["counts"]["market_downgrades"] == 1
    assert diagnosis["candidates"] == [root.name]
    assert diagnosis["counts"]["current_blocks"] == 1


def test_opening_evidence_excludes_resume_and_conflicts_and_handles_midday():
    from src.backtest.selection_opening import opening_evidence

    days = [date(2026, 6, d) for d in (5, 8, 9)]
    snap = dict(version=1, source="resumed", before_market="open", before_review="wait")
    data = {"allocation_audit": snap}
    assert opening_evidence(data, "20260608-123000", days, "wait")["before_review"] is None
    snap["source"] = "pipeline"
    row = opening_evidence(data, "20260608-123000", days, "open")
    assert row["source"] == "conflict" and row["before_review"] is None
    assert row["session"] == "closed"
    assert opening_evidence({}, "20260607-100000", days, "wait")["session"] == "closed"
    assert opening_evidence({}, "20260610-100000", days, "wait")["session"] == "unknown"


def test_opening_probe_distinguishes_hard_block_from_reduced_sizing():
    from src.backtest.selection_opening import opening_evidence

    days = [date(2026, 6, d) for d in (5, 8, 9)]
    regime = {"regime": "trending_up", "risk_level": "medium_high", "volatility_bucket": "extreme"}
    data = {"selection_context": {"market_regime": regime, "account_summary": {"available_cash": 0}}}
    row = opening_evidence(data, "20260608-100000", days, "wait")
    assert row["legacy_blocks"] and not row["current_blocks"]
    assert row["cash"] == "nonpositive" and row["before_market"] is None
    regime["risk_level"] = "high"
    assert opening_evidence(data, "20260608-100000", days, "wait")["current_blocks"]


@pytest.mark.parametrize("after_market,account_blocks", [("open", 1), (None, 0)])
def test_account_downgrade_requires_distinct_market_snapshot(after_market, account_blocks):
    from src.backtest.selection_opening import opening_evidence

    snap = dict(version=1, source="pipeline", before_market="open", before_review="wait", after_market=after_market)
    evidence = opening_evidence({"allocation_audit": snap}, "20260608-100000", [], None)
    counts = experiment.opening_diagnosis([dict(before_review="wait", action="wait", opening=evidence)])["counts"]
    assert counts["account_downgrades"] == account_blocks
    assert counts["market_downgrades"] == 0
