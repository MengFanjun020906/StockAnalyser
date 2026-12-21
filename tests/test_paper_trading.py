# -*- coding: utf-8 -*-
"""Paper-trading shadow books: ledger, fills, A/B gates and idempotency."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.agent.paper_trading import artifacts, runner
from src.agent.paper_trading.rules import (
    Bar,
    PlanLevels,
    affordable_quantity,
    buy_fees,
    entry_fill_price,
    exit_instructions,
    is_limit_locked,
    sell_fees,
)
from src.agent.paper_trading.store import PaperTradingStore

DAY = date(2026, 11, 24)
DECISION_DAY = date(2026, 11, 23)


class _FakeSession:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return self

    def first(self):
        return ("600519",)


class _FakeDb:
    """Only allows ``with db.get_session()``; data helpers are patched."""

    def get_session(self):
        return _FakeSession()


def _config(tmp_path, **overrides):
    values = dict(
        agent_paper_trading_enabled=True,
        agent_paper_trading_db_dir=str(tmp_path / "books"),
        agent_paper_trading_trace_dir=str(tmp_path / "agent_traces"),
        agent_paper_trading_output_dir=str(tmp_path / "out"),
        agent_paper_trading_initial_cash=100000.0,
        agent_paper_trading_max_position_pct=20.0,
        agent_paper_trading_max_positions=5,
        agent_paper_trading_max_ingest_per_run=5,
        agent_paper_trading_benchmark="000985.CSI",
        agent_paper_trading_entry_fill_mode="touch",
        database_path=str(tmp_path / "main.db"),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def _plan(
    symbol="600519",
    *,
    ai_action="open",
    source=artifacts.SOURCE_SELECTION,
    ai_pct=20.0,
    engine_pct=None,
    entry_low=10.0,
    entry_high=10.5,
    valid_from="2026-11-24",
    valid_until="2026-12-01",
):
    return {
        "symbol": symbol,
        "plan_id": f"plan-{symbol}",
        "generation_status": "generated",
        "scenario_id": f"scn-{symbol}",
        "entry_low": entry_low,
        "entry_high": entry_high,
        "stop_loss": 9.5,
        "target_1": 11.5,
        "target_2": 12.5,
        "target_1_exit_ratio": 0.5,
        "valid_from": valid_from,
        "valid_until": valid_until,
        "run_id": "run-1",
        "source": source,
        "ai_action": ai_action,
        "ai_position_pct": ai_pct,
        "engine_position_pct": engine_pct,
        "priority": 0,
    }


def _bar(open_=10.6, high=10.8, low=10.4, close=10.7, pct=1.0, volume=1000.0):
    return Bar(DAY, open_, high, low, close, volume, pct)


def _patch_session(monkeypatch, bars, calendar=None, closes=None):
    monkeypatch.setattr(runner, "_load_bars", lambda session, day, symbols: dict(bars))
    monkeypatch.setattr(runner, "_calendar", lambda session: list(calendar or [DAY]))

    def _fake_benchmark_close(config, code, day):
        bar = bars.get(code) or bars.get("000985.CSI") or bars.get("000985")
        return bar.close if bar is not None else None

    monkeypatch.setattr(runner, "_benchmark_close", _fake_benchmark_close)
    monkeypatch.setattr(
        runner,
        "_close_on_or_before",
        lambda session, code, day, cache=None: (closes or {}).get((code, day)),
    )


def _store(tmp_path, book="A"):
    return PaperTradingStore(tmp_path / "books" / f"{book.lower()}.db", book)


# ---------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------
def test_touch_entry_fills_at_zone_upper_edge():
    levels = PlanLevels("600519", "p", "s", 10.0, 10.5, 9.5, 11.5, 12.5, 0.5, None)
    assert entry_fill_price(_bar(open_=10.6, low=10.4), levels) == 10.5
    assert entry_fill_price(_bar(open_=9.8, low=9.7), levels) == 9.8
    assert entry_fill_price(_bar(open_=10.8, low=10.6), levels) is None


def test_close_mode_requires_close_inside_zone():
    levels = PlanLevels("600519", "p", "s", 10.0, 10.5, 9.5, 11.5, 12.5, 0.5, None)
    assert entry_fill_price(_bar(low=10.1, close=10.4), levels, mode="close") == 10.4
    assert entry_fill_price(_bar(low=10.1, close=10.8), levels, mode="close") is None


def test_stop_takes_priority_over_target_on_same_bar():
    position = {
        "quantity": 1000,
        "available_quantity": 1000,
        "stop_loss": 9.5,
        "target_1": 11.5,
        "target_2": 12.5,
        "target_1_exit_ratio": 0.5,
        "target_1_done": 0,
    }
    result = exit_instructions(position, _bar(open_=10.6, high=12.6, low=9.4, close=10.0))
    assert len(result) == 1
    assert result[0].reason == "stop_loss"


def test_t1_blocks_same_day_sell():
    position = {
        "quantity": 1000,
        "available_quantity": 0,
        "stop_loss": 9.5,
        "target_1": 11.5,
        "target_2": None,
        "target_1_exit_ratio": 0.5,
        "target_1_done": 0,
    }
    assert exit_instructions(position, _bar(high=13.0, low=8.0)) == []


def test_limit_locked_blocks_buy_and_sell():
    one_word_up = Bar(DAY, 11.0, 11.0, 11.0, 11.0, 1000.0, 10.0)
    one_word_down = Bar(DAY, 9.0, 9.0, 9.0, 9.0, 1000.0, -10.0)
    assert is_limit_locked(one_word_up, "600519", "up") is True
    assert is_limit_locked(one_word_down, "600519", "down") is True
    assert is_limit_locked(one_word_up, "300750", "up") is False


def test_fees_are_charged_on_both_sides():
    assert buy_fees(10000.0, DAY) == pytest.approx(5.1, abs=0.01)
    assert sell_fees(10000.0, DAY) == pytest.approx(10.1, abs=0.01)
    assert affordable_quantity(cash=100000.0, budget=5000.0, price=10.5, trade_date=DAY) == 400


# ---------------------------------------------------------------------------
# artifact parsing / ingest
# ---------------------------------------------------------------------------
def test_parse_selection_artifact_reads_action_and_decision_date(tmp_path):
    trace = tmp_path / "agent_traces" / "20261123-180000-trace-abc"
    trace.mkdir(parents=True)
    payload = {
        "selection_context": {"run_id": "20261123-180000-trace-abc"},
        "final_report_json": {
            "portfolio_allocation": {
                "summary": {"portfolio_action": "wait"},
                "full": {
                    "positions_plan": [
                        {"code": "000001", "action": "open", "initial_position_pct": 15},
                        {"code": "600519", "action": "wait", "initial_position_pct": 0},
                    ]
                },
            }
        },
    }
    (trace / "stock_selection.json").write_text(json.dumps(payload), encoding="utf-8")

    records = artifacts.discover_selection_artifacts(tmp_path / "agent_traces")
    assert len(records) == 1
    record = records[0]
    assert record.decision_date == DECISION_DAY
    assert [(order.symbol, order.ai_action) for order in record.orders] == [
        ("000001", "open"),
        ("600519", "wait"),
    ]


def test_parse_single_analysis_maps_buy_to_open():
    row = SimpleNamespace(
        id=1,
        query_id="q-1",
        code="000001",
        name="平安银行",
        operation_advice="观望",
        raw_result=json.dumps({"decision_type": "buy"}),
    )
    record = artifacts.parse_single_analysis_row(row, decision_date=DAY)
    assert record is not None
    assert record.source == artifacts.SOURCE_SINGLE
    assert record.orders[0].ai_action == "open"


def test_ingest_is_idempotent_by_source_and_run_id(tmp_path):
    store = _store(tmp_path)
    record = {
        "source": artifacts.SOURCE_SELECTION,
        "run_id": "run-1",
        "decision_date": DAY.isoformat(),
        "artifact_path": "x",
        "ingested_at": "2026-11-24T18:10:00",
        "payload": {"orders": []},
    }
    assert store.record_ingest(record) is True
    assert store.record_ingest(record) is False
    assert len(store.ingests()) == 1


def test_ingest_materializes_plan_and_skips_duplicate(tmp_path, monkeypatch):
    config = _config(tmp_path)
    trace = tmp_path / "agent_traces" / "20261123-180000-trace-abc"
    trace.mkdir(parents=True)
    payload = {
        "selection_context": {"run_id": "20261123-180000-trace-abc"},
        "final_report_json": {
            "portfolio_allocation": {
                "summary": {"portfolio_action": "wait"},
                "full": {
                    "positions_plan": [
                        {"code": "000001", "action": "open", "initial_position_pct": 15}
                    ]
                },
            }
        },
    }
    (trace / "stock_selection.json").write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(runner, "resolve_engine_plan", lambda *args, **kwargs: _plan("000001"))
    monkeypatch.setattr(runner, "_calendar", lambda session: [DECISION_DAY, DAY, date(2026, 11, 25)])
    monkeypatch.setattr(runner, "discover_single_analysis", lambda *args, **kwargs: [])

    store = _store(tmp_path, "A")
    first = runner.ingest_artifacts(
        config=config,
        db=_FakeDb(),
        session_date=DAY,
        stores={"A": store},
    )
    assert first["ingested"] == 1
    plan = store.plan_for("000001", DAY)
    assert plan is not None
    assert plan["valid_from"] == DAY.isoformat()
    assert plan["ai_action"] == "open"

    second = runner.ingest_artifacts(
        config=config,
        db=_FakeDb(),
        session_date=DAY,
        stores={"A": store},
    )
    assert second["ingested"] == 0
    assert len(store.ingests()) == 1


# ---------------------------------------------------------------------------
# A / B book gates
# ---------------------------------------------------------------------------
def test_a_book_requires_ai_open(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan(ai_action="wait")])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["status"] == "ok"
    assert result["trades"] == 0
    assert store.positions_on(DAY) == []


def test_a_book_buys_when_ai_says_open(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan(ai_action="open")])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["trades"] == 1
    trades = store.trades_on(DAY)
    assert trades[0]["price"] == 10.5
    assert trades[0]["quantity"] == 1900
    assert store.positions_on(DAY)[0]["available_quantity"] == 0  # T+1


def test_b_book_ignores_ai_wording_but_follows_engine_zone(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "B")
    store.save_plans(DECISION_DAY, [_plan(ai_action="wait", ai_pct=None, engine_pct=25.0)])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="B", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["trades"] == 1
    assert store.trades_on(DAY)[0]["quantity"] == 2300  # 25% of 100k at 10.5


def test_b_book_does_not_consume_single_analysis_artifacts(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "B")
    store.save_plans(
        DECISION_DAY,
        [_plan(ai_action="open", source=artifacts.SOURCE_SINGLE)],
    )
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="B", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["trades"] == 0


def test_plan_before_valid_from_is_not_executed(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "B")
    store.save_plans(DECISION_DAY, [_plan(valid_from="2026-11-25")])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="B", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["trades"] == 0


def test_close_inside_zone_flag_is_recorded(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan()])
    _patch_session(
        monkeypatch,
        {"600519": _bar(low=10.1, close=10.9), "000985": _bar(close=13.67)},
    )

    runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    trade = store.trades_on(DAY)[0]
    assert trade["close_in_zone"] == 0
    assert store.list_decisions()[0]["close_in_zone"] == 0


# ---------------------------------------------------------------------------
# session idempotency / no-artifact day
# ---------------------------------------------------------------------------
def test_day_without_artifacts_only_records_nav(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    _patch_session(monkeypatch, {"000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["status"] == "ok"
    assert result["trades"] == 0
    assert len(store.nav_curve()) == 1
    assert store.trades_on(DAY) == []


def test_empty_book_records_cash_nav_without_session_bars(tmp_path, monkeypatch):
    """An empty book must still appear on the dashboard before its first trade."""

    config = _config(tmp_path)
    store = _store(tmp_path, "A")

    class _NoBarSession(_FakeSession):
        def first(self):
            return None

    class _NoBarDb:
        def get_session(self):
            return _NoBarSession()

    _patch_session(monkeypatch, {})

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_NoBarDb(), write_report=False
    )

    assert result["status"] == "ok"
    assert result["positions_count"] == 0
    curve = store.nav_curve()
    assert len(curve) == 1
    assert curve[0]["equity"] == 100000.0
    assert curve[0]["positions_count"] == 0


def test_pending_plan_still_requires_a_bar(tmp_path, monkeypatch):
    """Guard: a book with a live plan must not settle without a close price."""

    config = _config(tmp_path)
    store = _store(tmp_path, "B")
    store.save_plans(DECISION_DAY, [_plan()])

    class _NoBarSession(_FakeSession):
        def first(self):
            return None

    class _NoBarDb:
        def get_session(self):
            return _NoBarSession()

    _patch_session(monkeypatch, {})

    result = runner.run_paper_session(
        book="B", as_of=DAY, config=config, store=store, db=_NoBarDb(), write_report=False
    )

    assert result["status"] == runner.STATUS_NO_BAR
    assert store.nav_curve() == []


def test_same_day_rerun_overwrites_instead_of_appending(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "B")
    store.save_plans(DECISION_DAY, [_plan()])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    for _ in range(2):
        runner.run_paper_session(
            book="B", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
        )

    assert len(store.nav_curve()) == 1
    assert len(store.trades_on(DAY)) == 1
    assert len(store.positions_on(DAY)) == 1


def test_historical_rewrite_is_refused(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    _patch_session(monkeypatch, {"000985": _bar(close=13.67)})
    runner.run_paper_session(
        book="A", as_of=date(2026, 11, 25), config=config, store=store, db=_FakeDb(), write_report=False
    )
    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )
    assert result["status"] == "refused_historical_rewrite"


def test_disabled_switch_is_a_noop(tmp_path):
    config = _config(tmp_path, agent_paper_trading_enabled=False)
    result = runner.run_paper_books(config=config, db=_FakeDb())
    assert result == {"status": "disabled", "enabled": False, "books": {}}


# ---------------------------------------------------------------------------
# exits / decisions / report
# ---------------------------------------------------------------------------
def test_exit_sells_and_closes_decision(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan()])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})
    runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    sell_day = date(2026, 11, 25)
    sell_bars = {
        "600519": Bar(sell_day, 11.6, 11.6, 9.4, 9.6, 1000.0, -9.0),
        "000985": _bar(close=13.5),
    }
    _patch_session(monkeypatch, sell_bars, calendar=[DAY, sell_day])
    result = runner.run_paper_session(
        book="A", as_of=sell_day, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["positions_count"] == 0
    sells = [trade for trade in store.trades_on(sell_day) if trade["side"] == "sell"]
    assert sells and sells[0]["reason"] == "stop_loss"
    decisions = store.list_decisions()
    assert decisions[0]["status"] == "closed"
    assert decisions[0]["realized_return"] is not None


def test_t5_and_t20_returns_are_recorded(tmp_path, monkeypatch):
    store = _store(tmp_path, "A")
    store.upsert_decision(
        {
            "decision_id": "pd-test",
            "symbol": "600519",
            "entry_as_of": DAY.isoformat(),
            "entry_price": 10.0,
            "quantity": 1000,
            "entry_fees": 5.0,
            "status": "open",
            "close_in_zone": 1,
        }
    )
    calendar = [date.fromordinal(DAY.toordinal() + offset) for offset in range(0, 25)]
    closes = {
        ("600519", calendar[5]): 11.0,
        ("600519", calendar[20]): 12.0,
    }
    monkeypatch.setattr(
        runner,
        "_close_on_or_before",
        lambda session, code, day, cache=None: closes.get((code, day)),
    )
    runner._refresh_decisions(store, _FakeSession(), calendar=calendar, as_of=calendar[20])

    decision = store.list_decisions()[0]
    assert decision["t5_date"] == calendar[5].isoformat()
    assert decision["t5_return"] == pytest.approx(0.1 - 0.00151, abs=1e-5)
    assert decision["t20_date"] == calendar[20].isoformat()
    assert decision["status"] == "settled"
    assert decision["close_in_zone"] == 1


def test_report_writes_both_books(tmp_path, monkeypatch):
    config = _config(tmp_path)
    bars = {"600519": _bar(), "000985": _bar(close=13.67)}
    _patch_session(monkeypatch, bars)
    for book, action in (("A", "open"), ("B", "wait")):
        store = _store(tmp_path, book)
        store.save_plans(DECISION_DAY, [_plan(ai_action=action, ai_pct=20.0, engine_pct=20.0)])
        runner.run_paper_session(
            book=book, as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
        )

    report = runner.build_paper_report(config=config, books=["A", "B"])
    output = tmp_path / "out"

    assert (output / "report.json").exists()
    assert (output / "nav_curve_A.csv").exists()
    assert (output / "nav_curve_B.csv").exists()
    assert (output / "decisions_B.csv").exists()
    assert report["books"]["A"]["account"]["equity"] > 0
    assert report["books"]["B"]["close_mode"]["fills"] == 1
    assert report["comparison"]["decisions_b"] == 1


# ---------------------------------------------------------------------------
# risk guard / position cap
# ---------------------------------------------------------------------------
def test_position_cap_truncates_plan_budget(tmp_path, monkeypatch):
    config = _config(tmp_path, agent_paper_trading_position_cap_pct=5.0)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan(ai_action="open", ai_pct=20.0)])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    # 20% of 100k would buy 1900 shares; the 5% hard cap leaves room for 400.
    assert store.trades_on(DAY)[0]["quantity"] == 400


def test_risk_guard_is_disabled_by_default(tmp_path, monkeypatch):
    config = _config(tmp_path)
    store = _store(tmp_path, "A")
    store.save_plans(DECISION_DAY, [_plan(ai_action="open")])
    _patch_session(monkeypatch, {"600519": _bar(), "000985": _bar(close=13.67)})

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["risk_guard"]["enabled"] is False
    assert result["risk_guard"]["triggered"] is False


def _seed_drawdown_book(store):
    """Two settled sessions ending 10% below the peak, holding one position."""

    store.ensure_account(100000.0)
    store.save_nav(
        "2026-11-20",
        {
            "cash": 100000.0,
            "market_value": 0.0,
            "equity": 100000.0,
            "benchmark_close": 13.0,
            "benchmark_nav": 100000.0,
            "positions_count": 0,
        },
    )
    store.save_nav(
        "2026-11-23",
        {
            "cash": 40000.0,
            "market_value": 50000.0,
            "equity": 90000.0,
            "benchmark_close": 13.2,
            "benchmark_nav": 99000.0,
            "positions_count": 1,
        },
    )
    store.save_positions(
        "2026-11-23",
        [
            {
                "symbol": "600519",
                "quantity": 1000,
                "available_quantity": 1000,
                "avg_price": 50.0,
                "last_price": 50.0,
                "stop_loss": 45.0,
                "target_1": 60.0,
                "target_2": 70.0,
                "target_1_exit_ratio": 0.5,
                "target_1_done": 0,
                "decision_id": "pd-old",
            }
        ],
    )


def test_drawdown_guard_stops_opening_and_holds_through_stop_loss(tmp_path, monkeypatch):
    config = _config(tmp_path, agent_paper_trading_max_drawdown_pct=5.0)
    store = _store(tmp_path, "A")
    _seed_drawdown_book(store)
    store.save_plans(DECISION_DAY, [_plan(symbol="000001", ai_action="open")])
    _patch_session(
        monkeypatch,
        {
            "600519": Bar(DAY, 46.0, 47.0, 44.0, 44.5, 1000.0, -3.0),  # stop-loss touched
            "000001": _bar(),  # entry zone touched
            "000985": _bar(close=13.67),
        },
    )

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["risk_guard"]["triggered"] is True
    assert result["risk_guard"]["drawdown_pct"] == pytest.approx(-10.0, abs=0.01)
    assert store.trades_on(DAY) == []  # no new buy, no stop-loss sell
    held = store.positions_on(DAY)
    assert len(held) == 1
    assert held[0]["symbol"] == "600519"
    assert held[0]["quantity"] == 1000


def test_drawdown_guard_below_threshold_keeps_normal_rules(tmp_path, monkeypatch):
    config = _config(tmp_path, agent_paper_trading_max_drawdown_pct=50.0)
    store = _store(tmp_path, "A")
    _seed_drawdown_book(store)
    store.save_plans(DECISION_DAY, [_plan(symbol="000001", ai_action="open")])
    _patch_session(
        monkeypatch,
        {
            "600519": Bar(DAY, 46.0, 47.0, 44.0, 44.5, 1000.0, -3.0),
            "000001": _bar(),
            "000985": _bar(close=13.67),
        },
    )

    result = runner.run_paper_session(
        book="A", as_of=DAY, config=config, store=store, db=_FakeDb(), write_report=False
    )

    assert result["risk_guard"]["triggered"] is False
    sides = {trade["symbol"]: trade["side"] for trade in store.trades_on(DAY)}
    assert sides == {"600519": "sell", "000001": "buy"}


@pytest.mark.parametrize("book", ["C", "E"])
def test_featured_session_uses_only_prior_picks_and_exits_once(tmp_path, monkeypatch, book):
    from datetime import timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.storage import StockDaily

    engine = create_engine("sqlite://")
    StockDaily.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    tomorrow = DAY + timedelta(days=1)
    with factory() as session:
        for offset in range(-21, 2):
            opening = 9 if offset == 1 else 10
            session.add(StockDaily(
                date=DAY + timedelta(days=offset), code="600519", open=opening,
                high=10.2, low=8.9 if offset == 1 else 9.8, close=10, volume=5000,
            ))
        session.commit()
    config = _config(tmp_path)
    for day in (DECISION_DAY, DAY):
        folder = Path(config.agent_paper_trading_trace_dir) / day.strftime("%Y%m%d-190000-trace-one")
        folder.mkdir(parents=True)
        for kind in ("stock_selection", "summary"):
            (folder / f"{kind}.json").write_text('{"success":true}')
        (folder / "judge_decision.json").write_text('{"summary":{"final_action":"wait"}}')
        code = "600519" if day == DECISION_DAY else "000001"
        (folder / "final.md").write_text(f"| 机会首选 | {code} |\n| 执行首选 | {code} |\n| 可观察标的 | 600000 |")
    monkeypatch.setattr(runner, "_benchmark_close", lambda *args: None)
    store = _store(tmp_path, book)
    kwargs = dict(config=config, db=SimpleNamespace(get_session=factory), store=store, book=book, write_report=False)
    for _ in range(2):
        runner.run_paper_session(as_of=DAY, **kwargs)
        assert len(store.trades_on(DAY)) == 1
        assert store.ingests()[0]["payload"]["filled"] == ["600519"]
        buy = store.trades_on(DAY)[0]
        assert buy["amount"] <= 15000 and buy["quantity"] % 100 == 0
        assert len(store.ingests()) == 1
    monkeypatch.setattr(runner, "_risk_guard", lambda *args: dict(
        stop_opening=True, hold_through_stop_loss=True, threshold_pct=1, drawdown_pct=-2))
    runner.run_paper_session(as_of=tomorrow, **kwargs)
    sale = store.trades_on(tomorrow)[0]
    assert sale["reason"] == "stop_loss" and sale["price"] < 9
    assert store.positions_on(tomorrow) == []
    assert store.list_decisions()[0]["status"] == "closed"
    engine.dispose()


def test_finished_window_nested_verdict_and_preopen_rerun(tmp_path):
    from src.agent.paper_trading.featured import signals

    def write(name, finished, code, **fields):
        root = tmp_path / name
        root.mkdir()
        (root / "summary.json").write_text(json.dumps(dict(success=True, finished_at=finished)))
        report = {"judge_decision": {"summary": {"final_action": "wait"}},
                  "featured_picks": [dict(code=code, **fields)]}
        (root / "stock_selection.json").write_text(json.dumps(dict(success=True, final_report_json=report)))
        return root

    morning = write("20261124-080000-trace-daily", "2026-11-24T00:25:00+00:00", "600001")
    write("20261123-080000-trace-old", "2026-11-23T08:25:00", "600002")
    write("20261124-081000-trace-expired", "2026-11-24T08:31:00", "600003", signal_valid_until="2026-11-23")
    write("20261124-082000-trace-future", "2026-11-24T08:32:00", "600004", quote_trade_date="2026-11-24")
    opening = write("20261124-090000-trace-open", "2026-11-24T09:30:00", "600005")
    conflict = write("20261124-083000-trace-conflict", "2026-11-24T08:35:00", "600006")
    (conflict / "judge_decision.json").write_text('{"summary":{"final_action":"reject"}}')
    write("20261124-084000-trace-price", "2026-11-24T08:51:00", "600007", conflict=True)
    write("20261124-081200-trace-same", "2026-11-24T08:24:59", "600001")
    skips = []
    assert signals(tmp_path, DECISION_DAY, DAY, skips) == {"600001": morning.name}
    assert len(skips) == 5
    assert signals(tmp_path, DAY, date(2026, 11, 25)) == {"600005": opening.name}


@pytest.mark.parametrize("book", ["C", "E"])
def test_scheduled_legacy_report_reaches_ledger_and_explains_risk(tmp_path, monkeypatch, book):
    from datetime import timedelta
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from src.storage import StockDaily

    config = _config(tmp_path)
    folder = Path(config.agent_paper_trading_trace_dir) / "20261124-080000-trace-daily-selection"
    folder.mkdir(parents=True)
    (folder / "summary.json").write_text('{"success":true,"finished_at":"2026-11-24T08:25:00"}')
    (folder / "stock_selection.json").write_text(json.dumps({
        "success": True, "final_report_json": {"judge_decision": {"summary": {"final_action": "wait"}}},
    }))
    (folder / "final.md").write_text("| 机会首选 | 688825 |\n| 执行首选 | 688825 |")
    engine = create_engine("sqlite://")
    StockDaily.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        for offset in range(-21, 1):
            session.add(StockDaily(date=DAY + timedelta(days=offset), code="688825",
                                   open=40, high=41, low=39, close=40, volume=5000))
        session.commit()
    monkeypatch.setattr(runner, "_benchmark_close", lambda *args: None)
    store = _store(tmp_path, book)
    for _ in range(2):
        runner.run_paper_session(as_of=DAY, config=config, db=SimpleNamespace(get_session=factory),
                                 book=book, store=store, write_report=False)
    history = store.recent_execution(DAY.isoformat())
    assert len(history) == 1
    assert history[0]["triggered"] == 1 and history[0]["filled"] == 0
    assert "风险预算" in history[0]["details"][0]["reason"]
    assert store.ingests()[0]["payload"]["picks"] == {"688825": folder.name}
    engine.dispose()


@pytest.mark.parametrize("bar,expected", [
    (_bar(open_=10.9, high=11, low=10.1, close=10.3), 10.3),
    (_bar(open_=10.2, high=11, low=10.1, close=10.9), None),
    (_bar(open_=10.2, high=11, low=9.4, close=10.3), None),
    (_bar(open_=10.2, high=10.2, low=10.2, close=10.2), None),
    (_bar(open_=10.2, high=10.5, low=10.3, close=10.4), None),
])
def test_conditional_close_requires_valid_quote_and_intact_stop(bar, expected):
    from src.agent.paper_trading.conditional import fill

    plan = dict(_plan(), trigger="次日收盘价在观察区间内")
    price, reason = fill(plan, bar)
    assert price == expected
    assert bool(reason) == (expected is None)
