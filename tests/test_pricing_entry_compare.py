import sqlite3
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts.pricing_entry_compare import VARIANTS, compare, evaluate_group
from scripts.pricing_entry_replay import run
from src.agent.pricing.backtest import _evaluate_scenario, _normalize_bars
from src.agent.pricing.entry_shadow import PARAMS, _regime
from tests.test_deterministic_price_plan_backtest import _rules, _scenario


def test_fixed_date_never_rolls_or_shortens_the_order_and_exit_window():
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE stock_daily(code, date, open, high, low, close, volume, amount)")
        db.executemany("INSERT INTO stock_daily VALUES ('600001', ?, 10, 10, 10, 10, 100, 1000)", [
            ((date(2026, 6, 1) + timedelta(days=index)).isoformat(),) for index in range(38)
        ])
        def skipped(day):
            return run(db, ["600001"], 5, 1, [day])["skipped"]

        assert skipped("2026-07-10") == {"missing_session": 1}
        assert skipped("2026-06-02") == {"short_forward": 1}
        assert skipped("2026-06-01") == {"short_history": 1}


def _sample(symbol, day, **returns):
    rows = {key: {"selected": False} for key in VARIANTS}
    for key, value in returns.items():
        rows[key] = {
            "selected": True, "filled_at": day, "net_return_pct": value,
            "outcome": "WIN" if value > 0 else "LOSS", "evaluation_status": "evaluated",
        }
    return {
        "symbol": symbol, "session": day, "entries": rows,
        "window_end": (date.fromisoformat(day) + timedelta(days=55)).isoformat(),
    }


def test_paired_windows_count_cash_as_zero_and_drop_unknown_for_all():
    samples = [
        _sample("a", "2026-05-01", H=2), _sample("b", "2026-05-02", A=-1),
        _sample("c", "2026-05-03", H=20),
    ]
    samples[-1]["entries"]["I"] = {"selected": True, "evaluation_status": "evaluated", "outcome": "UNRESOLVED"}
    result = evaluate_group(samples)
    assert result["matched"] == 2
    assert result["metrics"]["H"]["mean_trade_pct"] == 2
    assert result["metrics"]["H"]["opportunity_bps"] == 100
    assert result["metrics"]["H"]["delta_vs_a_bps"] == 150
    assert result["metrics"]["H"]["without_best_day_bps"] == 0


def test_best_day_removal_groups_all_symbols_with_same_date():
    result = evaluate_group([
        _sample("a", "2026-05-01", I=2), _sample("b", "2026-05-01", I=3),
        _sample("c", "2026-05-02", I=-1),
    ])
    assert result["metrics"]["I"]["without_best_day_bps"] == -100


def test_later_winner_cannot_replace_frozen_candidate():
    early = [_sample("a", "2026-05-01", H=2, I=10), _sample("b", "2026-05-02", H=1, I=-1)]
    late = [_sample("c", "2026-09-01", H=-2, I=5), _sample("d", "2026-09-02", H=-1, I=4)]
    report = compare(early, late)
    assert report["screened_candidate"] == "H"
    assert not report["repeated_advantage"]
    with pytest.raises(ValueError, match="overlap"):
        compare(early, [_sample("e", "2026-05-20")])
    with pytest.raises(ValueError, match="symbol"):
        compare(early, [_sample("a", "2026-09-02")])


@pytest.mark.parametrize("step,expected", [(1, "rising"), (-1, "falling"), (0, "mixed")])
def test_regime_uses_completed_closes(step, expected):
    bars = [SimpleNamespace(close=Decimal(100 + step * index)) for index in range(60)]
    assert _regime(bars) == expected
    assert _regime(bars[:-1]) == "unknown"


def test_strict_reclaim_keeps_pattern_requirement_and_rejects_weak_close():
    bars = _normalize_bars([
        dict(date="2026-08-11", open=99, high=100, low=96, close=99.5, volume=700),
        dict(date="2026-08-12", open=99, high=102, low=98, close=101, volume=1000),
    ])
    kwargs = dict(market_rules=_rules(), params=PARAMS, max_hold_trading_days=2)
    assert _evaluate_scenario(_scenario(), bars, **kwargs)["confirmed_at"] == "2026-08-11"
    strict = _evaluate_scenario(_scenario(), bars, shadow_require_reclaim=True, **kwargs)
    assert strict["confirmed_at"] is None
