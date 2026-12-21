"""Paired, offline experiments on scores recorded before returns were known."""
from collections import Counter, defaultdict
from decimal import Decimal
from math import isfinite
from statistics import mean, median

from src.agent.pricing.featured_shadow import first_session_entries, trade
from src.agent.paper_trading.featured import TICK

# Published rubric in stock_selection_prompts. Rejects remain ineligible in every arm.
LIMITS = dict(technical=25, fundamental=20, market_sector=15, news_event=15, account_fit=15, data_quality=10)


def score_error(row):
    parts, total = row.get("score_breakdown"), row.get("score")
    if not isinstance(parts, dict) or set(parts) != set(LIMITS):
        return "missing_parts"
    if not all(type(x) in (float, int) and isfinite(x) for x in [total, *parts.values()]):
        return "invalid_score"
    if abs(sum(parts.values()) - total) > 1e-6:
        return "inconsistent_total"
    if any(not 0 <= parts[k] <= limit for k, limit in LIMITS.items()):
        return "out_of_range"
    return None


def score_arms(record):
    """Freeze top-one portfolios. Split the slot equally across exact ties."""
    if record.get("fallback"):
        return None, "fallback"
    rows = record.get("scores", [])
    if any(r.get("screening_result") not in ("reject", "monitor", "deep_dive") for r in rows):
        return None, "unknown_status"
    candidates = [r for r in rows if r["screening_result"] != "reject"]
    if len(candidates) < 2:
        return None, "too_few_candidates"
    codes = [str(r.get("code")) for r in candidates]
    if len(set(codes)) != len(codes) or any(len(c) != 6 or not c.isdigit() for c in codes):
        return None, "invalid_or_duplicate"
    for row in candidates:
        error = score_error(row)
        if error:
            return None, error

    arms = {"equal": sorted(codes)}
    for removed in (None, *LIMITS):
        values = {code: row["score"] - row["score_breakdown"].get(removed, 0)
                  for code, row in zip(codes, candidates)}
        top = max(values.values())
        arms[removed or "full"] = sorted(code for code, score in values.items() if score == top)
    return arms, None


def paired(rows, left, right):
    """Each opening date has one vote, including days on which nothing changed."""
    spreads = defaultdict(list)
    ends = {}
    changed = set()
    for row in rows:
        day = row["entry"]
        ends[day] = row["end"]
        spreads[day].append(row["values"][left] - row["values"][right])
        if row["arms"][left] != row["arms"][right]:
            changed.add(day)
    daily = {day: mean(values) for day, values in sorted(spreads.items())}
    independent = []
    last_end = None
    for day, value in daily.items():
        if last_end is None or day > last_end:
            independent.append(value)
            last_end = ends[day]
    values = sorted(daily.values())
    return dict(days=len(values), reports=len(rows), changed_days=len(changed),
                mean_pp=mean(values) if values else None, median_pp=median(values) if values else None,
                positive_days=sum(x > 0 for x in values), negative_days=sum(x < 0 for x in values),
                without_best_pp=mean(values[:-1]) if len(values) > 1 else None,
                nonoverlap_days=len(independent), nonoverlap_pp=mean(independent) if independent else None,
                daily=daily)


def screening(records, evaluate):
    rows, skipped, finals = [], {}, []
    for record in records:
        trace = record["trace"]
        if not record.get("entry") or record["status"] == "invalid_report":
            skipped[trace] = record["status"]
            continue
        arms, error = score_arms(record)
        if error:
            skipped[trace] = error
            continue
        # Require data even for non-winners. Never backfill with a lower-ranked candidate.
        outcomes = {c: evaluate(c, record["entry"]) for c in arms["equal"]}
        if any(x is None for x in outcomes.values()):
            skipped[trace] = "missing_price_or_immature"
            continue
        returns = {c: x["net_alpha_pp"] for c, x in outcomes.items()}
        featured = record.get("featured", [])
        if len(featured) == 1 and featured[0] in returns:
            arms["final"] = featured
        row = dict(trace=trace, entry=record["entry"], end=next(iter(outcomes.values()))["end"],
                   arms=arms, net_alpha_pp=returns,
                   values={key: mean(returns[c] for c in picks) for key, picks in arms.items()})
        rows.append(row)
        if "final" in arms:
            finals.append(row)
    comparisons = {k: paired(rows, "full", k) for k in ("equal", *LIMITS)}
    comparisons["final_minus_full"] = paired(finals, "final", "full")
    return dict(comparisons=comparisons, rows=rows, skipped=skipped, exclusions=Counter(skipped.values()))


def execution_arms(bars, previous, atr, rising):
    """Cross entry and protective stop policies. Two-session horizon, identical costs, cash earns zero."""
    fills = first_session_entries(bars[0], previous, atr, rising, TICK)
    return {k + suffix: trade(bars, fills[k], 2, atr, TICK, stop_atr=stop)
            for k in "BCE" for suffix, stop in (("", None), ("_stop", Decimal("1.5")))}
