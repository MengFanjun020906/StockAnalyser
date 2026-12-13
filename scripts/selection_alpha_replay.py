"""Read historical report headlines and measure selection independently of execution."""
import argparse
import json
import re
import sqlite3
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agent.pricing.params import PRICE_PLAN_PARAMS_V1 as PARAMS  # noqa: E402
from src.backtest.factor_eval.data import load_benchmark_series  # noqa: E402


from src.agent.paper_trading.featured import headlines  # noqa: E402

BENCHMARK = "000985.CSI"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def reports(directory, counts):
    for path in sorted(directory.glob("*/stock_selection.json")):
        folder = path.parent
        counts["traces"] += 1
        if _read(path).get("success") is not True or _read(folder / "summary.json").get("success") is not True:
            counts["unsuccessful"] += 1
            continue
        action = (_read(folder / "judge_decision.json").get("summary") or {}).get("final_action")
        counts["decision_" + str(action)] += 1
        if action not in ("wait", "monitor", "open"):
            counts["no_positive_watch_decision"] += 1
            continue
        final = folder / "final.md"
        groups = headlines(final.read_text(encoding="utf-8")) if final.exists() else {}
        if not groups:
            counts["legacy_or_missing_headline"] += 1
            continue
        if not groups["headline"]:
            counts["empty_headline"] += 1
            continue
        discovery = _read(folder / "candidate_discovery.json").get("full") or {}
        groups["pool"] = {
            str(item["code"]) for item in discovery.get("candidates") or []
            if isinstance(item, dict) and re.fullmatch(r"\d{6}", str(item.get("code")))
        }
        groups["others"] = groups["pool"] - groups["headline"]
        day = datetime.strptime(folder.name[:8], "%Y%m%d").date()
        counts["included_reports"] += 1
        yield folder.name, day, groups


def _prices(db, code, start, end):
    return {date.fromisoformat(day): (opening, high, low, close, volume, factor)
            for day, opening, high, low, close, volume, factor in db.execute(
                "SELECT s.date,s.open,s.high,s.low,s.close,s.volume,a.adj_factor "
                "FROM stock_daily s LEFT JOIN factors.stock_adj_factors a "
                "ON a.code=s.code AND a.date=s.date WHERE s.code=? AND s.date BETWEEN ? AND ?",
                (code, start.isoformat(), end.isoformat()),
            )}


def outcome(prices, benchmark, start, end):
    if start not in prices or end not in prices:
        return None, "missing_bar"
    first, last = prices[start], prices[end]
    if any(not value or value <= 0 for bar in (first, last) for value in bar):
        return None, "missing_factor_or_invalid_bar"
    if first[1] == first[2] or last[1] == last[2]:
        return None, "one_price_endpoint"
    opening = benchmark[start]["open"]
    if not opening or not benchmark[end]["close"]:
        return None, "missing_index_price"
    relative = last[3] * last[5] / (first[0] * first[5])
    index = benchmark[end]["close"] / opening - 1
    buy = float(PARAMS.reference_buy_cost_bps + PARAMS.reference_buy_slippage_bps) / 10000
    sell = float(PARAMS.reference_sell_cost_bps + PARAMS.reference_sell_slippage_bps) / 10000
    return {
        "return_pct": (relative - 1) * 100, "index_pct": index * 100,
        "alpha_pp": (relative - 1 - index) * 100,
        "net_alpha_pp": (relative * (1 - sell) / (1 + buy) - 1 - index) * 100,
        "factor_changed": first[5] != last[5],
    }, None


def aggregate(rows):
    by_day = defaultdict(list)
    for row in rows:
        by_day[row["entry"]].append(row)
    if not by_day:
        return {"days": 0, "observations": 0}
    daily = [{key: mean(item[key] for item in items)
              for key in ("return_pct", "index_pct", "alpha_pp", "net_alpha_pp")}
             for items in by_day.values()]
    alpha = [item["alpha_pp"] for item in daily]
    return {
        "days": len(daily), "observations": len(rows), "symbols": len({item["code"] for item in rows}),
        **{key: round(mean(item[key] for item in daily), 4) for key in daily[0]},
        "median_alpha_pp": round(median(alpha), 4),
        "positive_days": sum(value > 0 for value in alpha),
        "without_best_day_pp": round(mean(sorted(alpha)[:-1]), 4) if len(alpha) > 1 else None,
    }


def non_overlapping(rows):
    """Keep the earliest available basket after each previous basket closes."""
    end = None
    selected = set()
    for row in sorted(rows, key=lambda item: item["entry"]):
        if end is None or row["entry"] > end:
            selected.add(row["entry"])
            end = row["end"]
    return [row for row in rows if row["entry"] in selected]


def replay(db, traces, benchmark):
    calendar = sorted(benchmark)
    prices = {}
    output = {}
    for horizon in (2, 5, 10, 20):
        missing = Counter()
        observations = {}
        spreads = defaultdict(lambda: defaultdict(list))
        for trace, day, groups in traces:
            index = bisect_right(calendar, day)
            if day < calendar[0] or index + horizon > len(calendar):
                missing["immature_or_uncovered_reports"] += 1
                continue
            start, end = calendar[index], calendar[index + horizon - 1]
            returns = {}
            for code in sorted(groups["headline"] | groups["pool"]):
                if code not in prices:
                    prices[code] = _prices(db, code, min(signal for _, signal, _ in traces), calendar[-1])
                result, error = outcome(prices[code], benchmark, start, end)
                if error:
                    missing[error] += 1
                    continue
                returns[code] = result["alpha_pp"]
                row = observations.setdefault((start, code), {
                    "entry": str(start), "end": str(end), "code": code, "groups": [],
                    "reports": [], **result,
                })
                row["reports"].append(trace)
                row["groups"] = sorted(set(row["groups"]) | {key for key in groups if code in groups[key]})
            for left, right in (("headline", "others"), ("featured", "watch"), ("featured", "pool"),
                                ("opportunity", "conditional")):
                first = groups.get(left, set()) & returns.keys()
                if right != "pool":
                    first -= groups.get(right, set())
                else:
                    first &= groups["pool"]
                second = (groups.get(right, set()) - groups.get(left, set())) & returns.keys()
                if first and second:
                    comparison = "remaining_pool" if right == "pool" else right
                    spreads[left + "_minus_" + comparison][str(start)].append(
                        mean(returns[code] for code in first) - mean(returns[code] for code in second)
                    )
        rows = list(observations.values())
        shortlisted = [row for row in rows if "featured" in row["groups"]]
        paired = {}
        for key, days in spreads.items():
            daily = {day: round(mean(values), 5) for day, values in days.items()}
            paired[key] = {"days": len(days), "mean": round(mean(daily.values()), 4),
                           "positive_days": sum(value > 0 for value in daily.values()), "daily": daily}
        by_entry = defaultdict(list)
        for item in shortlisted:
            by_entry[item["entry"]].append(item["net_alpha_pp"])
        daily_net = [mean(values) for values in by_entry.values()]
        output[str(horizon)] = {
            "missing": missing,
            "groups": {key: aggregate([row for row in rows if key in row["groups"]])
                       for key in sorted({key for row in rows for key in row["groups"]})},
            "paired_pp": paired,
            "featured_stability": {
                "non_overlapping": aggregate(non_overlapping(shortlisted)),
                "net_positive_days": sum(value > 0 for value in daily_net),
                "net_without_best_day_pp": round(mean(sorted(daily_net)[:-1]), 4) if len(daily_net) > 1 else None,
                "before_july": aggregate([row for row in shortlisted if row["entry"] < "2026-07-01"]),
                "from_july": aggregate([row for row in shortlisted if row["entry"] >= "2026-07-01"]),
                "unchanged_factor": aggregate([row for row in shortlisted if not row["factor_changed"]]),
            },
            "rows": rows,
        }
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    data = args.data.resolve()
    counts = Counter()
    traces = list(reports(data / "agent_traces", counts))
    if not traces:
        parser.error("no completed reports with watchlists")
    benchmark = load_benchmark_series(
        BENCHMARK, min(day for _, day, _ in traces) - timedelta(days=14), date.today(),
        cache_dir=data / "factor_eval_cache", allow_fetch=False,
    ).bars
    if not benchmark:
        parser.error("missing local index cache")
    with closing(sqlite3.connect((data / "stock_analysis.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS factors", ((data / "adj_factors.db").as_uri() + "?mode=ro",))
        result = replay(db, traces, benchmark)
    print(json.dumps({"counts": counts, "index": BENCHMARK, "index_end": str(max(benchmark)),
                      "horizons": result}, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
