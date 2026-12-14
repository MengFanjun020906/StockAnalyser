"""Offline matched execution experiments on archived featured stocks."""
import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import mean, median

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.selection_alpha_replay import _prices
from src.agent.pricing.anchors import calculate_atr
from src.agent.pricing.backtest import _normalize_bars, _evaluate_scenario
from src.agent.pricing.featured_shadow import entries, pullback_limit, trade
from src.agent.pricing.entry_shadow import PARAMS
from src.agent.pricing.plan import evaluate_price_plan
from src.agent.pricing.snapshot import PricePlanSnapshotBuilder
from src.agent.pricing.schemas import ScenarioRole

EXITS = (2, 3, 5, 10, "trail")


def simulate(db, code, day):
    history = PARAMS.daily_evaluation_bars + PARAMS.daily_warmup_bars
    past = pd.read_sql_query(
        "SELECT date,open,high,low,close,volume,amount FROM stock_daily WHERE code=? AND date<? "
        "ORDER BY date DESC LIMIT ?", db, params=(code, day, history),
    ).iloc[::-1].reset_index(drop=True)
    if len(past) < 21:
        return None, "short_history"
    session = date.fromisoformat(past.iloc[-1]["date"])
    snapshot = PricePlanSnapshotBuilder(
        history_loader=lambda *args, **kwargs: (past, "stock_daily"),
        chip_loader=lambda *args, **kwargs: None, fallback_to_network=False,
    ).build(code, as_of=session)
    if snapshot.actual_as_of_session != session or not snapshot.price_scale_verified:
        return None, "unverified_session"
    prices = _prices(db, code, session, date.today())
    if session not in prices or not prices[session][-1]:
        return None, "factor"
    factor = Decimal(str(prices[session][-1]))
    forward = []
    for stamp in sorted(prices)[1:19]:
        opening, high, low, close, volume, adjustment = prices[stamp]
        if not adjustment or not volume:
            break
        ratio = Decimal(str(adjustment)) / factor
        forward.append(dict(date=stamp, volume=volume, **{
            key: Decimal(str(value)) * ratio
            for key, value in zip(("open", "high", "low", "close"), (opening, high, low, close))
        }))
    bars = _normalize_bars(forward)
    if len(bars) < 11 or str(bars[0]["date"]) != day:
        return None, "incomplete_window"
    daily = snapshot.daily_bars
    atr = calculate_atr(daily, PARAMS.atr_period)
    tick = snapshot.market_rules.tick_size
    rising = daily[-1].close > mean(bar.close for bar in daily[-20:]) and daily[-1].close > daily[-21].close
    fills = entries(bars, daily[-1].close, atr, max(bar.high for bar in daily[-20:]), rising, tick)
    plan = evaluate_price_plan(snapshot, PARAMS)
    primary = next((item for item in plan.scenarios if item.role == ScenarioRole.PRIMARY), None)
    fills["A"] = None
    status = plan.generation_status.value
    if primary:
        result = _evaluate_scenario(primary, bars, market_rules=snapshot.market_rules,
                                    params=PARAMS, max_hold_trading_days=10)
        status = result["outcome"]
        if status == "UNRESOLVED":
            return None, "ambiguous_entry"
        if result["filled_at"]:
            index = next(index for index, bar in enumerate(bars) if str(bar["date"]) == result["filled_at"])
            fills["A"] = (index, Decimal(str(result["entry_price"])))
    grid = {f"{key}-{exit_rule}": trade(bars, fills[key], exit_rule, atr, tick, key == "A")
            for key in "ABCDE" for exit_rule in EXITS}
    if None in grid.values():
        return None, "blocked_or_incomplete_exit"
    return dict(code=code, day=day, baseline=status, grid=grid,
                signal_close=float(daily[-1].close), atr=float(atr),
                one_day_limit=float(pullback_limit(daily[-1].close, atr, tick)),
                rising=rising, opening=float(bars[0]["open"])), None


def metrics(samples, key):
    days = defaultdict(list)
    trades = []
    for sample in samples:
        row = sample["grid"][key]
        days[sample["day"]].append(row["net"])
        if row["reason"] != "no_fill":
            trades.append(row["net"])
    daily = sorted(mean(values) for values in days.values())
    return dict(days=len(days), fills=len(trades), wins=sum(value > 0 for value in trades),
                net=mean(daily) if daily else None, median=median(daily) if daily else None,
                without_best=mean(daily[:-1]) if len(daily) > 1 else None,
                without_best_two=mean(daily[:-2]) if len(daily) > 2 else None,
                worst=min(trades, default=None), per_trade=mean(trades) if trades else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    archive = json.loads(args.archive.read_text())
    picks = sorted({(row["entry"], row["code"]) for group in archive["horizons"].values()
                    for row in group["rows"] if "featured" in row["groups"]})
    samples, skipped = [], []
    with closing(sqlite3.connect((args.data / "stock_analysis.db").resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS factors", ((args.data / "adj_factors.db").resolve().as_uri() + "?mode=ro",))
        for day, code in picks:
            result, error = simulate(db, code, day)
            if error:
                skipped.append([day, code, error])
            else:
                samples.append(result)
    if not samples:
        parser.error("no matched samples")
    groups = {"all": samples, "early": [row for row in samples if row["day"] < "2026-07-01"],
              "late": [row for row in samples if row["day"] >= "2026-07-01"]}
    summary = {name: {key: metrics(rows, key) for key in samples[0]["grid"]} for name, rows in groups.items()}
    print(json.dumps(dict(summary=summary, skipped=skipped, samples=samples), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
