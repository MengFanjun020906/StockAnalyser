from decimal import Decimal

from scripts.featured_execution import metrics
from src.agent.pricing.featured_shadow import entries, pullback_limit, trade

TICK = Decimal("0.01")
ATR = Decimal("4")


def bar(day, opening, high, low, close):
    return dict(date=day, open=Decimal(opening), high=Decimal(high), low=Decimal(low), close=Decimal(close))


def test_one_day_limit_never_fills_on_next_day_and_breakout_waits():
    bars = [bar(1, 100, 106, 99, 105), bar(2, 101, 102, 97, 98)]
    fills = entries(bars, Decimal(100), ATR, Decimal(104), True, TICK)
    assert fills["C"] is None
    assert fills["D"] == (1, 101)
    assert fills["E"] == fills["B"]
    assert pullback_limit(Decimal(100), Decimal("4.011"), TICK) == Decimal("97.99")


def test_gap_guard_and_improved_limit():
    bars = [bar(1, 94, 101, 93, 100), bar(2, 99, 101, 96, 99)]
    fills = entries(bars, Decimal(100), ATR, Decimal(104), True, TICK)
    assert fills["E"] is None
    assert fills["C"] == (0, 94)
    assert fills["D"] is None


def test_trailing_stop_no_entry_day_exit_and_gap_down():
    bars = [bar(1, 100, 120, 80, 105), bar(2, 92, 113, 90, 101)]
    row = trade(bars, (0, Decimal(100)), "trail", ATR, TICK)
    assert row["sell"] == "2" and row["reason"] == "stop"
    assert row["exit"] < 92 and row["net"] < -8
    assert trade(bars, (0, Decimal(100)), 2, ATR, TICK)["reason"] == "timeout"


def test_cash_and_equal_day_weight():
    rows = [dict(day=day, grid={"C-2": {"reason": reason, "net": value}})
            for day, reason, value in [(1, "timeout", 4), (1, "timeout", 6), (2, "no_fill", 0)]]
    result = metrics(rows, "C-2")
    assert result["net"] == 2.5
    assert result["per_trade"] == 5
    assert result["without_best"] == 0
