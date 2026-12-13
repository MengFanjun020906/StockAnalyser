"""Compare frozen shadow rules on matched opportunities, separated in time and by symbol."""
import argparse
import json
from collections import defaultdict
from datetime import date
from math import isfinite
from pathlib import Path
from statistics import mean, median


VARIANTS = "ABCDEFGHI"


def _resolved(row):
    if not row["selected"]:
        return True
    if row.get("evaluation_status") != "evaluated":
        return False
    if row.get("outcome") in {"WIN", "LOSS"}:
        value = row.get("net_return_pct")
        return bool(row.get("filled_at")) and value is not None and isfinite(value)
    return row.get("outcome") in {"EXPIRED", "NOT_FILLED", "INVALIDATED"} and not row.get("filled_at")


def _without_best_day(values, days):
    totals = defaultdict(float)
    for value, day in zip(values, days):
        totals[day] += value
    if len(totals) < 2:
        return None
    best = max(totals, key=totals.get)
    return round(100 * mean(value for value, day in zip(values, days) if day != best), 5)


def evaluate_group(samples):
    matched = [sample for sample in samples if all(
        _resolved(sample["entries"][variant]) for variant in VARIANTS
    )]
    if not matched:
        raise ValueError("no common resolved windows")
    days = [sample["session"] for sample in matched]
    baseline = [sample["entries"]["A"].get("net_return_pct") or 0 for sample in matched]
    metrics = {}
    for variant in VARIANTS:
        rows = [sample["entries"][variant] for sample in matched]
        trades = [row["net_return_pct"] for row in rows if row.get("filled_at")]
        returns = [row.get("net_return_pct") or 0 for row in rows]
        delta = [value - original for value, original in zip(returns, baseline)]
        metrics[variant] = {
            "selected": sum(row["selected"] for row in rows),
            "filled": len(trades),
            "wins": sum(value > 0 for value in trades),
            "mean_trade_pct": round(mean(trades), 4) if trades else None,
            "median_trade_pct": round(median(trades), 4) if trades else None,
            "worst_trade_pct": min(trades, default=None),
            "opportunity_bps": round(mean(returns) * 100, 5),
            "delta_vs_a_bps": round(mean(delta) * 100, 5),
            "without_best_day_bps": _without_best_day(returns, days),
            "delta_without_best_day_bps": _without_best_day(delta, days),
            "loss_bps": round(mean(min(value, 0) for value in returns) * 100, 5),
            "trade_days": len({day for day, row in zip(days, rows) if row.get("filled_at")}),
        }
    return {
        "matched": len(matched), "excluded": len(samples) - len(matched),
        "sessions": sorted(set(days)), "metrics": metrics,
    }


def _passes(row):
    return all((row[key] or 0) > 0 for key in (
        "opportunity_bps", "delta_vs_a_bps", "without_best_day_bps", "delta_without_best_day_bps",
    ))


def compare(early, late):
    if not early or not late:
        raise ValueError("both groups require --details")
    symbols = [sample["symbol"] for sample in [*early, *late]]
    if len(set(symbols)) != len(symbols):
        raise ValueError("each symbol must occur only once across both groups")
    for sample in [*early, *late]:
        if date.fromisoformat(sample["session"]) >= date.fromisoformat(sample["window_end"]):
            raise ValueError("invalid forward window")
    if max(sample["window_end"] for sample in early) >= min(sample["session"] for sample in late):
        raise ValueError("forward windows overlap the validation period")
    screening = evaluate_group(early)
    eligible = [key for key in VARIANTS if _passes(screening["metrics"][key])]
    leader = max(eligible, key=lambda key: screening["metrics"][key]["opportunity_bps"], default=None)
    validation = evaluate_group(late)
    return {
        "screening": screening, "validation": validation, "screened_candidate": leader,
        "repeated_advantage": bool(leader and _passes(validation["metrics"][leader])),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("early", type=Path)
    parser.add_argument("late", type=Path)
    args = parser.parse_args()
    groups = [json.loads(path.read_text(encoding="utf-8")).get("samples") for path in (args.early, args.late)]
    print(json.dumps(compare(*groups), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
