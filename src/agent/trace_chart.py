"""Read chart data against the dated price plan. Never refetch today's quote."""
from datetime import date
from math import isfinite

from src.services.history_loader import load_history_df


def _bars(records, cutoff):
    rows = {}
    for row in records:
        try:
            day = str(row.get("trade_date") or row.get("date"))[:10]
            if date.fromisoformat(day) > cutoff:
                continue
            o, h, low, c = (float(row[key]) for key in ("open", "high", "low", "close"))
            if not all(isfinite(v) and v > 0 for v in (o, h, low, c)) or not low <= min(o, c) <= max(o, c) <= h:
                continue
            vol = float(row.get("volume") or 0)
            rows[day] = [day, o, h, low, c, vol if isfinite(vol) and vol >= 0 else None]
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return rows


def chart_for_plan(payload):
    from .pricing.schemas import PricePlanArtifact

    plan = PricePlanArtifact.model_validate(payload)
    cutoff = plan.actual_as_of_session
    seed = _bars([bar.model_dump() for s in plan.scenarios for bar in s.confirmation_seed_bars], cutoff)
    frame, _ = load_history_df(plan.symbol, days=140, target_date=cutoff, minimum_records=5,
                               require_target_date=True, fallback_to_network=False)
    history = _bars(frame.to_dict("records") if frame is not None else [], cutoff)
    # Do not overlay a different adjustment basis on the recorded decision.
    if any(day not in history or abs(history[day][4] - row[4]) > 0.005 for day, row in seed.items()):
        history = seed
    if cutoff.isoformat() not in history or len(history) < 2:
        return None
    zones = []
    for scenario in plan.scenarios:
        if scenario.price_relation.value == "invalidated":
            continue
        zones.append({"low": float(scenario.entry_low), "high": float(scenario.entry_high),
                      "label": {"primary": "主方案", "secondary": "备选方案", "observation": "观察区"}[scenario.role.value],
                      "rank": scenario.base_rank})
    return {"symbol": plan.symbol, "asof": cutoff.isoformat(), "zones": zones,
            "bars": [history[day] for day in sorted(history)[-140:]]}
