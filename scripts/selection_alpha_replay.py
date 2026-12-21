"""Read historical report headlines and measure selection independently of execution."""
import argparse
import json
import re
import sqlite3
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, time, timedelta
from math import isfinite
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.agent.pricing.params import PRICE_PLAN_PARAMS_V1 as PARAMS  # noqa: E402
from src.backtest.factor_eval.data import load_benchmark_series  # noqa: E402
from src.backtest.selection_opening import opening_evidence  # noqa: E402


from src.agent.paper_trading.artifacts import decision_date_from_run_id  # noqa: E402
from src.agent.paper_trading.featured import (  # noqa: E402
    completion_time, focus_error, headlines, read_action, read_focus,
)

BENCHMARK = "000985.CSI"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def session_for(folder, summary, calendar):
    """Return the opening auction strictly after publication, with prior session."""
    stamp = decision_date_from_run_id(folder.name)
    if not stamp:
        raise ValueError("missing run date")
    completed = completion_time(summary, stamp)
    locate = bisect_left if completed.time() < time(9, 30) else bisect_right
    i = locate(calendar, completed.date())
    if not 0 < i < len(calendar) or stamp < calendar[i - 1]:
        return None
    return calendar[i - 1], calendar[i]


def _stage(folder, selection, key):
    report = selection.get("final_report_json") or {}
    stages = (selection.get("selection_context") or {}).get("stages") or {}
    return report.get(key) or stages.get(key) or _read(folder / (key + ".json")) or {}


def allocation_before_review(folder, action):
    """The final allocation may already include judge overrides. Only trust ordered events."""
    path = folder / "events.ndjson"
    if not path.is_file() or not action:
        return None
    events = []
    try:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if "selection_resume_reused_stage" in line:
                    resumed = json.loads(line)
                    if (resumed.get("payload") or {}).get("stage") == "portfolio_allocation":
                        return None
                if "selection_allocation_done" not in line and "selection_judge_done" not in line:
                    continue
                event = json.loads(line)
                if event.get("type") in ("selection_allocation_done", "selection_judge_done"):
                    events.append(event)
        if [event["type"] for event in events] != ["selection_allocation_done", "selection_judge_done"]:
            return None
        if events[1]["payload"]["summary"]["final_action"] != action:
            return None
        before = events[0]["payload"]["summary"]["portfolio_action"]
        return before if before in ("wait", "reject", "open", "monitor") else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def reports(directory, counts, calendar, audit):
    """Keep screening observations even when the final decision rejects the basket."""
    for path in sorted(directory.glob("*/stock_selection.json")):
        folder = path.parent
        counts["traces"] += 1
        record = {"trace": folder.name, "status": "invalid_report"}
        audit.append(record)
        try:
            selection = _read(path)
            summary = _read(folder / "summary.json")
            record["scheduled"] = summary.get("source") == "daily_selection"
            if selection.get("success") is not True or summary.get("success") is not True:
                record["status"] = "unsuccessful"
                record["outer_success"] = summary.get("success") is True
                record["selection_failed"] = selection.get("success") is False
                continue
            action = read_action(folder, selection)
            counts["decision_" + str(action)] += 1
            record.update(action=action, legacy_time=len(str(summary.get("finished_at") or "")) <= 10)
            allocation = _stage(folder, selection, "portfolio_allocation")
            event_action = allocation_before_review(folder, action)
            try:
                info = opening_evidence(selection, folder.name, calendar, event_action)
                record["opening"] = info
                record["before_review"] = info["before_review"]
            except (TypeError, ValueError, AttributeError):
                # Diagnostics must not remove an otherwise valid pick from the return series.
                record["opening_invalid"] = True
                record["before_review"] = None
            record["archived_allocation"] = (allocation.get("summary") or {}).get("portfolio_action")
            screen = _stage(folder, selection, "candidate_screening")
            record["scores"] = [
                {key: row.get(key) for key in ("code", "score", "score_breakdown", "screening_result")}
                for row in (screen.get("full") or {}).get("shortlist") or []
            ]
            record["fallback"] = "fallback" in str(screen.get("summary")).lower()
            window = session_for(folder, summary, calendar)
            if not window:
                record["status"] = "outside_calendar"
                continue
            previous, entry = window
            record["entry"] = str(entry)
            if action not in ("wait", "monitor", "open"):
                record["status"] = "no_positive_watch_decision"
                continue
            final = folder / "final.md"
            groups = headlines(final.read_text(encoding="utf-8")) if final.exists() else {}
            focus = read_focus(folder, selection, groups)
            featured = set()
            record["skips"] = []
            for item in focus:
                reason = focus_error(item, entry)
                if reason:
                    record["skips"].append(reason)
                else:
                    featured.add(str(item["code"]))
            if not groups and not focus:
                record["status"] = "legacy_or_missing_headline"
                continue
            for key in ("primary", "opportunity", "conditional"):
                if key in groups:
                    groups[key] &= featured
            groups["featured"] = featured
            groups["headline"] = featured | groups.get("watch", set())
            if not groups["headline"]:
                record["status"] = "empty_headline"
                continue
            discovery = _stage(folder, selection, "candidate_discovery").get("full") or {}
            groups["pool"] = {
                str(item["code"]) for item in discovery.get("candidates") or []
                if isinstance(item, dict) and re.fullmatch(r"[0-9]{6}", str(item.get("code")))
            }
            groups["others"] = groups["pool"] - groups["headline"]
            positions = (allocation.get("full") or {}).get("positions_plan") or []
            record["execution_modes"] = {
                str(item["code"]): item.get("execution_mode") for item in positions
                if isinstance(item, dict) and str(item.get("code")) in featured
            }
            record.update(status="included_reports", featured=sorted(featured), pool=sorted(groups["pool"]))
            yield folder.name, previous, groups
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            record["status"] = "invalid_report"
        finally:
            counts[record["status"]] += 1


def local_index(data):
    root = data / "agent_traces"
    dates = [stamp for folder in root.iterdir() if (stamp := decision_date_from_run_id(folder.name))]
    bars = load_benchmark_series(
        BENCHMARK, min(dates, default=date.today()) - timedelta(days=90), date.today(),
        cache_dir=data / "factor_eval_cache", allow_fetch=False,
    ).bars
    if bars:
        with closing(sqlite3.connect((data / "stock_analysis.db").as_uri() + "?mode=ro", uri=True)) as db:
            dates = db.execute("SELECT DISTINCT date FROM stock_daily WHERE date BETWEEN ? AND ?",
                               (str(min(bars)), str(max(bars))))
            possible = {date.fromisoformat(d) for (d,) in dates} - bars.keys()
            gaps = [day for day in possible if db.execute(
                "SELECT 1 FROM stock_daily WHERE date=? AND code GLOB '[036][0-9][0-9][0-9][0-9][0-9]' LIMIT 1",
                (str(day),),
            ).fetchone()]
            if gaps:
                raise ValueError(f"指数交易日缓存有缺口，最早缺少 {min(gaps)}，已停止回放")
    return bars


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
    if any(not value or not isfinite(value) or value <= 0 for bar in (first, last) for value in bar):
        return None, "missing_factor_or_invalid_bar"
    if any(not bar[2] <= min(bar[0], bar[3]) <= max(bar[0], bar[3]) <= bar[1] for bar in (first, last)):
        return None, "invalid_ohlc"
    if first[1] == first[2] or last[1] == last[2]:
        return None, "one_price_endpoint"
    opening = benchmark[start].get("open")
    if any(not x or not isfinite(x) or x <= 0 for x in (opening, benchmark[end].get("close"))):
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


def replay(db, traces, benchmark, *, price_loader=None):
    calendar = sorted(benchmark)
    prices = {}
    earliest = min((signal for _, signal, _ in traces), default=None)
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
                    prices[code] = price_loader(code) if price_loader else _prices(db, code, earliest, calendar[-1])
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
    benchmark = local_index(data)
    if not benchmark:
        parser.error("missing local index cache")
    audit = []
    traces = list(reports(data / "agent_traces", counts, sorted(benchmark), audit))
    if not traces:
        parser.error("no completed reports with covered watchlists")
    with closing(sqlite3.connect((data / "stock_analysis.db").as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS factors", ((data / "adj_factors.db").as_uri() + "?mode=ro",))
        result = replay(db, traces, benchmark)
    print(json.dumps({"counts": counts, "index": BENCHMARK, "index_end": str(max(benchmark)),
                      "horizons": result, "audit": audit}, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
