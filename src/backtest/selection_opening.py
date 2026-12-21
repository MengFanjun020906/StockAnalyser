"""Diagnose pre-review opening recommendations without reconstructing missing model outputs."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
from math import isfinite

from src.agent.regime import market_blocks_open

ACTIONS = ("wait", "reject", "open", "monitor")


def _cash_state(account):
    value = account.get("available_cash")
    if value is None:
        return "missing"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "invalid"
    if isinstance(value, bool) or not isfinite(amount):
        return "invalid"
    return "positive" if amount > 0 else "nonpositive"


def _session(trace, timestamp, calendar):
    try:
        if timestamp:
            stamp = datetime.fromisoformat(timestamp)
            if stamp.tzinfo:
                stamp = stamp.astimezone(timezone(timedelta(hours=8)))
        else:
            stamp = datetime.strptime(trace[:15], "%Y%m%d-%H%M%S")
    except (ValueError, TypeError):
        return "unknown"
    if not calendar or not calendar[0] <= stamp.date() <= calendar[-1]:
        return "unknown"
    clock = stamp.time()
    if stamp.date() not in calendar:
        return "closed"
    if time(9, 30) <= clock < time(11, 30) or time(13) <= clock < time(15):
        return "intraday"
    return "closed"


def _legacy_market_block(regime):
    # Frozen 50b6392 rule. It also blocks extreme volatility in an uptrend.
    name, risk, volatility = (str(regime.get(k) or "").strip().lower()
                              for k in ("regime", "risk_level", "volatility_bucket"))
    return name in {"risk_off", "panic"} or risk in {"high", "extreme"} or volatility == "extreme"


def opening_evidence(selection, trace, calendar, event_action):
    """Only include diagnostic fields. Never export the account, amount or model text."""
    ctx = selection.get("selection_context") or {}
    stages = ctx.get("stages") or {}
    snapshot = selection.get("allocation_audit") or {}
    before, raw = event_action, None
    source = "events" if event_action else "unavailable"
    if snapshot:
        saved = snapshot.get("before_review")
        if snapshot.get("version") != 1 or snapshot.get("source") not in ("pipeline", "fallback"):
            source, before = "unavailable", None
        elif saved not in ACTIONS or (event_action and event_action != saved):
            source, before = "conflict", None
        else:
            source, before = snapshot["source"], saved
            if snapshot.get("before_market") in ACTIONS:
                raw = snapshot["before_market"]
    regime = ctx.get("market_regime") or {}
    market_known = bool(regime.get("regime") or regime.get("risk_level") or regime.get("volatility_bucket"))
    deep = (stages.get("single_stock_deep_dive") or {}).get("full") or {}
    summaries = [x.get("summary") or {} for x in deep.get("results") or [] if isinstance(x, dict)]
    pricing = (stages.get("pricing_agent") or {}).get("full") or {}
    selected = []
    for item in pricing.get("if_then_order_matrix") or []:
        if not isinstance(item, dict) or not item.get("selected_scenario"):
            continue
        matches = [s for s in item.get("scenarios") or [] if isinstance(s, dict)
                   and s.get("scenario_name") == item["selected_scenario"]]
        if len(matches) == 1:
            selected.append(matches[0].get("execution_mode") or "unknown")
    return dict(
        source=source, before_review=before, before_market=raw,
        after_market=snapshot.get("after_market") if raw and snapshot.get("after_market") in ACTIONS else None,
        prompt=(ctx.get("prompt_versions") or {}).get("stock_selection") or "unversioned",
        pricing="pricing_agent" in stages,
        cash=_cash_state(ctx.get("account_summary") or {}),
        session=_session(trace, snapshot.get("at"), calendar),
        timestamp_source="allocation" if snapshot.get("at") else "directory",
        legacy_blocks=_legacy_market_block(regime) if market_known else None,
        current_blocks=market_blocks_open(regime) if market_known else None,
        deep_actions=Counter(str(s.get("action_bias") or "unknown") for s in summaries),
        deep_strength=Counter(str(s.get("action_strength") or "unknown") for s in summaries),
        pricing_modes=Counter(selected),
    )


def opening_diagnosis(audit):
    counts, actions, pricing, cohorts = Counter(), Counter(), Counter(), defaultdict(Counter)
    candidates = []
    for record in audit:
        row = record.get("opening")
        if not row or not record.get("before_review") or not record.get("action"):
            continue
        counts["total"] += 1
        counts[row["timestamp_source"]] += 1
        counts["cash_" + row["cash"]] += 1
        counts["session_" + row["session"]] += 1
        counts["pre_open"] += row["before_review"] == "open"
        counts["raw_known"] += row["after_market"] is not None
        counts["market_downgrades"] += row["before_market"] == "open" and row["after_market"] in {"wait", "monitor", "reject"}
        counts["account_downgrades"] += row["after_market"] == "open" and row["before_review"] != "open"
        for gate in ("legacy_blocks", "current_blocks"):
            counts[gate] += row[gate] is True
        counts["changed"] += row["legacy_blocks"] != row["current_blocks"]
        counts["market_unknown"] += row["current_blocks"] is None
        actions.update(row["deep_actions"])
        pricing.update(row["pricing_modes"])
        cohort = cohorts[(row["prompt"], row["pricing"])]
        cohort["reports"] += 1
        cohort["cash_positive"] += row["cash"] == "positive"
        cohort["intraday"] += row["session"] == "intraday"
        cohort["deep_open"] += bool(row["deep_actions"].get("open"))
        cohort["pre_open"] += row["before_review"] == "open"
        if row["session"] == "intraday" and row["cash"] == "positive":
            candidates.append(record["trace"])
        elif row["session"] == "closed" and row["cash"] != "positive":
            counts["both"] += 1
    return dict(counts=counts, candidates=candidates, deep_actions=actions, pricing_modes=pricing,
                cohorts=[dict(prompt=k[0], pricing=k[1], **v) for k, v in sorted(cohorts.items())])
