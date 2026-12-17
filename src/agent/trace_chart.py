"""Read chart data against the dated price plan. Never refetch today's quote."""
from datetime import date, timedelta
from decimal import Decimal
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
            vol = float(row["volume"]) if row.get("volume") is not None else float("nan")
            rows[day] = [day, o, h, low, c, vol if isfinite(vol) and vol >= 0 else None]
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return rows


def chart_for_plan(payload, *, through=None):
    from .pricing.schemas import PricePlanArtifact

    plan = PricePlanArtifact.model_validate(payload)
    cutoff = plan.actual_as_of_session
    seed = _bars([bar.model_dump() for s in plan.scenarios for bar in s.confirmation_seed_bars], cutoff)
    frame, _ = load_history_df(plan.symbol, days=140, target_date=cutoff, minimum_records=5,
                               require_target_date=True, fallback_to_network=False)
    history = _bars(frame.to_dict("records") if frame is not None else [], cutoff)
    # Do not overlay a different adjustment basis on the recorded decision.
    mismatch = any(day not in history or abs(history[day][4] - row[4]) > 0.005 for day, row in seed.items())
    if mismatch:
        history = seed
    if cutoff.isoformat() not in history or len(history) < 2:
        return None
    zones = []
    for scenario in sorted(plan.scenarios, key=lambda item: item.base_rank):
        if scenario.price_relation.value == "invalidated":
            continue
        zones.append({"low": float(scenario.entry_low), "high": float(scenario.entry_high),
                      "label": {"primary": "主方案", "secondary": "备选方案", "observation": "观察区"}[scenario.role.value],
                      "rank": scenario.base_rank, "stop": float(scenario.stop_loss) if scenario.stop_loss else None,
                      "deadline": scenario.confirmation_deadline.isoformat()})
    result = {"symbol": plan.symbol, "asof": cutoff.isoformat(), "zones": zones,
              "bars": [history[day] for day in sorted(history)[-140:]]}
    if not through or through <= cutoff:
        return result
    # A bounded second read must overlap the frozen snapshot at the same price scale.
    end = min(through, cutoff + timedelta(days=90))
    if mismatch:
        result["notice"] = "历史行情与报告价格口径无法核对，仅展示原始快照。"
        return result
    later, _ = load_history_df(plan.symbol, days=100, target_date=end, minimum_records=2,
                               fallback_to_network=False)
    recent = _bars(later.to_dict("records") if later is not None else [], end)
    base = cutoff.isoformat()
    if base not in recent or any(abs(a - b) > 0.005 for a, b in zip(history[base][1:5], recent[base][1:5])):
        result["notice"] = "后续行情缺失或价格口径不一致，暂不复盘。"
        return result
    forward = [recent[key] for key in sorted(recent) if key > base and recent[key][5] != 0]
    result["forward"] = forward
    if not forward:
        result["notice"] = "暂无后续完整交易日行情。"
    else:
        scenarios = {scenario.base_rank: scenario for scenario in plan.scenarios}
        for zone in zones:
            zone["progress"] = _progress(scenarios[zone["rank"]], forward, plan.params_version)
    return result


def _progress(scenario, rows, version):
    """Review the original confirmation window, without generating orders or re-scoring."""
    from .pricing.confirmation import evaluate_confirmation_bar
    from .pricing.params import get_price_plan_params

    params = get_price_plan_params(version)
    if not params:
        return "规则版本未知，需复核"
    touch = None
    bars = []
    for day, *values in rows:
        if day < scenario.valid_from.isoformat():
            continue
        if day > scenario.confirmation_deadline.isoformat() or len(bars) >= scenario.confirmation_valid_trading_days:
            break
        if values[-1] is None:
            return "缺少成交量，无法核实"
        bars.append(dict(zip(("open", "high", "low", "close", "volume"), (Decimal(str(v)) for v in values))))
        i = len(bars) - 1
        check = evaluate_confirmation_bar(scenario, bars, i, params=params)
        if check.touched and touch is None:
            touch = i
        matched = touch is not None and i - touch < params.confirmation_after_touch_bars and check.pattern_confirmed
        if check.invalidated:
            return day + (" 信号冲突，需复核" if matched else " 已失效")
        if matched:
            if rows[-1][0] > scenario.confirmation_deadline.isoformat():
                return day + " 曾量价确认 · 确认窗口已结束"
            return day + " 量价确认，仍需复核其他条件"
    if not bars:
        return "缺少有效期内行情" if rows[-1][0] >= scenario.confirmation_deadline.isoformat() else "尚未生效"
    status = "已触及，量价未确认" if touch is not None else "尚未触及"
    if rows[-1][0] >= scenario.confirmation_deadline.isoformat() or len(bars) >= scenario.confirmation_valid_trading_days:
        return status + " · 已到期"
    return status
