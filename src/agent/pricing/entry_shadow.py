"""Offline entry experiments. Never emit a plan or an account permission."""
from dataclasses import replace
from decimal import Decimal

from .anchors import _anchor, build_anchors
from .backtest import _evaluate_scenario, _normalize_bars
from .clustering import AnchorCluster, build_support_clusters, cluster_sort_key, floor_to_tick
from .params import PRICE_PLAN_PARAMS_V1 as PARAMS
from .plan import (
    _build_scenarios, _critical_reasons, _deduplicated_resistances, _reference_net_rr,
    _weekly_filter, evaluate_price_plan,
)
from .schemas import AnchorRole, AnchorStatus, PricePlanSnapshot, ScenarioRole


def _setups(bars, atr):
    recent = bars[-21:-1]
    today = bars[-1]
    average = sum(bar.close for bar in bars[-10:]) / 10
    floor = min(bar.low for bar in bars[-5:])
    if (
        today.close > average and today.close > bars[-11].close
        and abs(floor - average) <= Decimal("0.35") * atr
        and Decimal("0.3") * atr <= today.close - floor <= atr
    ):
        yield "C", floor
    ceiling = max(bar.high for bar in recent)
    volume = sum((bar.volume for bar in recent), Decimal(0)) / len(recent)
    if (
        0 < today.close - ceiling <= atr
        and volume > 0 and today.volume >= Decimal("1.5") * volume
    ):
        yield "D", ceiling


def _entry_cap(stop, target, atr, tick):
    """Solve the engine's net reward/risk inequality before rounding down."""
    buy = 1 + (PARAMS.reference_buy_cost_bps + PARAMS.reference_buy_slippage_bps) / Decimal(10000)
    sell = 1 - (PARAMS.reference_sell_cost_bps + PARAMS.reference_sell_slippage_bps) / Decimal(10000)
    ratio = PARAMS.min_reference_net_rr_1
    return floor_to_tick(min(
        sell * (target + ratio * stop) / (buy * (1 + ratio)),
        target - PARAMS.min_target_gap_atr * atr,
        stop + PARAMS.max_stop_distance_atr * atr,
    ), tick)


def _trend_retest(snapshot, evidence):
    bars = snapshot.daily_bars
    price = snapshot.last_cash_price
    atr = evidence.atr
    tick = snapshot.market_rules.tick_size
    average = sum(bar.close for bar in bars[-10:]) / 10
    if price <= average or price <= bars[-11].close:
        return None, ["NO_RISING_TREND"]
    floor = floor_to_tick(min(bar.low for bar in bars[-3:]), tick)
    if not 0 < price - floor <= 2 * atr:
        return None, ["SUPPORT_OUT_OF_RANGE"]
    previous = bars[-21:-1]
    ceiling = max(bar.high for bar in previous)
    if price >= ceiling:
        if not any(kind == "D" for kind, _ in _setups(bars, atr)):
            return None, ["BREAKOUT_UNVERIFIED"]
        ceiling += min(2 * atr, ceiling - min(bar.low for bar in previous))
    overhead = [item.price for item in _deduplicated_resistances(evidence.anchors)
                if item.price > floor]
    target = floor_to_tick(min([ceiling, *overhead]), tick)
    stop = floor_to_tick(floor - PARAMS.stop_buffer_atr * atr, tick)
    cap = min(_entry_cap(stop, target, atr, tick), price, floor + PARAMS.max_zone_width_atr * atr)
    if cap < floor or stop <= 0:
        return None, ["TREND_RISK_BUDGET_INSUFFICIENT"]
    scenario = _retest(snapshot, evidence, "F", floor, cap=cap, target=target)
    if scenario.role == ScenarioRole.OBSERVATION:
        return None, scenario.scenario_reason_codes
    return scenario, []


def _retest(snapshot, evidence, variant, level, *, cap=None, target=None):
    tick = snapshot.market_rules.tick_size
    low = floor_to_tick(level, tick)
    high = floor_to_tick(min(snapshot.last_cash_price, level + PARAMS.zone_padding_atr * evidence.atr), tick)
    kind = {"C": "ma10_five_bar_low", "D": "volume_breakout_20", "F": "trend_three_bar_low"}[variant]
    support = _anchor(
        snapshot, anchor_type=kind, source_family="price_structure", price=low,
        role=AnchorRole.SUPPORT, direction="event", status=AnchorStatus.ELIGIBLE,
        confirmation_date=snapshot.actual_as_of_session, source_priority=0,
        age_bars=0, reaction_count=0, median_reaction_move_atr=Decimal(0),
        source_ref=kind, atr=evidence.atr, params=PARAMS, reason_codes=[],
    )
    anchors = [*evidence.anchors, support]
    if target is not None:
        high = floor_to_tick(cap, tick)
        anchors.append(_anchor(
            snapshot, anchor_type="trend_ceiling", source_family="price_structure", price=target,
            role=AnchorRole.RESISTANCE, direction="event", status=AnchorStatus.ELIGIBLE,
            confirmation_date=snapshot.actual_as_of_session, source_priority=0,
            age_bars=0, reaction_count=0, median_reaction_move_atr=Decimal(0),
            source_ref="trend_ceiling", atr=evidence.atr, params=PARAMS, reason_codes=[],
        ))
    cluster = AnchorCluster((support,), low, high, ("price_structure",), True, ())
    return _build_scenarios(
        snapshot, PARAMS, replace(evidence, anchors=anchors),
        [cluster], weekly_filter="supportive",
    )[0]


def entry_candidates(snapshot: PricePlanSnapshot):
    """B evaluates all original clusters. C and D each add one setup to B."""
    baseline = evaluate_price_plan(snapshot, PARAMS)
    primary = next((item for item in baseline.scenarios if item.role == ScenarioRole.PRIMARY), None)
    choices = {"A": primary, "B": None, "C": None, "D": None, "F": None}
    reasons = {"A": baseline.reason_codes}
    if _critical_reasons(snapshot, PARAMS):
        return choices, dict.fromkeys(choices, baseline.reason_codes)
    evidence = build_anchors(snapshot, PARAMS)
    weekly = _weekly_filter(snapshot.weekly_bars)
    clusters = build_support_clusters(
        evidence.anchors, atr=evidence.atr, tick_size=snapshot.market_rules.tick_size, params=PARAMS,
    )
    clusters.sort(key=lambda item: cluster_sort_key(
        item, last_cash_price=snapshot.last_cash_price, atr=evidence.atr,
    ))
    candidates = _build_scenarios(snapshot, PARAMS, evidence, clusters, weekly_filter=weekly)

    def distance(item):
        return max(0, snapshot.last_cash_price - item.entry_high)

    closest = min(
        (item for item in candidates if item.role != ScenarioRole.OBSERVATION
         and item.entry_low <= snapshot.last_cash_price),
        key=distance, default=None,
    )
    choices.update(B=closest, C=closest, D=closest)
    reasons["B"] = sorted({code for item in candidates for code in item.scenario_reason_codes})
    reasons.update(C=["NO_SETUP"], D=["NO_SETUP"], F=["WEEKLY_NOT_SUPPORTIVE"])
    if weekly == "supportive" and evidence.atr > 0:
        choices["F"], reasons["F"] = _trend_retest(snapshot, evidence)
        for variant, level in _setups(snapshot.daily_bars, evidence.atr):
            extra = _retest(snapshot, evidence, variant, level)
            reasons[variant] = extra.scenario_reason_codes
            if extra.role != ScenarioRole.OBSERVATION and (closest is None or distance(extra) < distance(closest)):
                choices[variant] = extra
    return choices, reasons


def _miss_diagnostics(scenario, bars, confirmed_at):
    """Hindsight only. Never feed the subsequent low into entry selection."""
    following = [bar for bar in bars if bar["date"].isoformat() > confirmed_at and bar["volume"] > 0]
    window = following[:scenario.order_valid_trading_days]
    if not window:
        return {}
    lowest = min(bar["low"] for bar in window)
    if lowest <= scenario.entry_high:
        return {}
    _, _, ratio = _reference_net_rr(
        entry_reference=lowest, stop_loss=scenario.stop_loss, target_1=scenario.target_1,
        params=PARAMS,
    )
    return {
        "order_window_low": float(lowest),
        "net_rr_at_low": float(ratio) if ratio is not None else None,
        "below_minimum_at_low": ratio is not None and ratio < PARAMS.min_reference_net_rr_1,
    }


def _regime(bars):
    """Use only completed bars up to the signal date."""
    if len(bars) < 60:
        return "unknown"
    price = bars[-1].close
    fast = sum(bar.close for bar in bars[-20:]) / 20
    slow = sum(bar.close for bar in bars[-60:]) / 60
    previous = sum(bar.close for bar in bars[-25:-5]) / 20
    if price > fast > slow and fast > previous:
        return "rising"
    if price < fast < slow and fast < previous:
        return "falling"
    return "mixed"


def replay_entries(snapshot, forward):
    choices, reasons = entry_candidates(snapshot)
    choices["E"] = choices["B"]
    reasons["E"] = reasons["B"]
    choices["G"] = choices["F"]
    reasons["G"] = reasons["F"]
    regime = _regime(snapshot.daily_bars)
    source = {"rising": "F", "mixed": "C"}.get(regime)
    for variant in ("H", "I"):
        choices[variant] = choices.get(source)
        reasons[variant] = reasons[source] if source else ["REGIME_ABSTAIN"]
    bars = [bar for bar in _normalize_bars(forward) if bar["date"] > snapshot.actual_as_of_session]
    rows = {}
    for variant, scenario in choices.items():
        row = {"diagnostics": reasons[variant], "selected": scenario is not None}
        if variant in ("H", "I"):
            row.update(regime=regime, source=source)
        if scenario:
            row.update(_evaluate_scenario(
                scenario, bars, market_rules=snapshot.market_rules, params=PARAMS,
                max_hold_trading_days=30, shadow_reclaim=variant in ("E", "G"),
                shadow_require_reclaim=variant == "I",
            ))
            if row["outcome"] == "NOT_FILLED":
                row.update(_miss_diagnostics(scenario, bars, row["confirmed_at"]))
            row.update(
                entry_low=float(scenario.entry_low), entry_high=float(scenario.entry_high),
                stop=float(scenario.stop_loss), target=float(scenario.target_1),
                net_rr=float(scenario.reference_net_rr_1),
                gap_pct=float((1 - scenario.entry_high / snapshot.last_cash_price) * 100),
                extra_setup=variant in ("C", "D") and scenario is not choices["B"],
            )
        rows[variant] = row
    return rows
