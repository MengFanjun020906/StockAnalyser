from decimal import Decimal
from types import SimpleNamespace

import pytest

from scripts.pricing_entry_replay import summarize
from src.agent.pricing.backtest import _evaluate_scenario, _normalize_bars
from src.agent.pricing.decision import build_review_artifact
from src.agent.pricing.entry_shadow import (
    PARAMS, _entry_cap, _miss_diagnostics, _retest, _setups, _trend_retest,
    entry_candidates, replay_entries,
)
from src.agent.pricing.anchors import AnchorBuildResult
from src.agent.pricing.plan import _reference_net_rr, evaluate_price_plan
from src.agent.pricing.report import render_price_plan_markdown
from src.agent.pricing.schemas import AnchorRole, AnchorStatus, ScenarioRole, TradePlanResult
from tests.test_deterministic_price_plan import _snapshot
from tests.test_deterministic_price_plan_backtest import _rules, _scenario


def test_cap_rounds_down_to_last_admissible_tick_after_costs():
    tick = Decimal("0.01")
    stop, target = Decimal("98"), Decimal("103")
    cap = _entry_cap(stop, target, Decimal("2"), tick)

    def ratio(price):
        return _reference_net_rr(
            entry_reference=price, stop_loss=stop, target_1=target, params=PARAMS,
        )[2]

    assert cap % tick == 0
    assert ratio(cap) >= PARAMS.min_reference_net_rr_1 > ratio(cap + tick)


def test_trend_plan_honors_recent_low_and_closer_overhead():
    snapshot = _snapshot()
    bars = [
        bar.model_copy(update={"close": Decimal("29.5"), "high": Decimal("31.2"),
                               "low": Decimal("29"), "open": Decimal("29.4")})
        for bar in snapshot.daily_bars
    ]
    bars[-1] = bars[-1].model_copy(update={"close": Decimal("30")})
    snapshot = snapshot.model_copy(update={"daily_bars": bars, "last_cash_price": Decimal("30")})
    evidence = AnchorBuildResult(anchors=[], atr=Decimal(1), structure_evidence={})
    scenario, reasons = _trend_retest(snapshot, evidence)
    assert not reasons
    assert scenario.stop_loss == Decimal("28.75")
    assert scenario.target_1 == Decimal("31.2")
    assert scenario.entry_low == Decimal("29") < scenario.entry_high < snapshot.last_cash_price
    assert scenario.reference_net_rr_1 >= PARAMS.min_reference_net_rr_1
    evidence.anchors.append(SimpleNamespace(
        role=AnchorRole.RESISTANCE, anchor_status=AnchorStatus.ELIGIBLE,
        source_family="price_structure", price=Decimal("29.4"), anchor_id="barrier",
    ))
    assert _trend_retest(snapshot, evidence) == (None, ["TREND_RISK_BUDGET_INSUFFICIENT"])


@pytest.mark.parametrize("blocked", [False, True])
def test_gap_stop_uses_first_tradable_open(blocked):
    bars = [
        dict(date="2026-08-11", open=100, high=101, low=97.5, close=100.5, volume=700),
        dict(date="2026-08-12", open=99, high=101, low=98, close=100, volume=1000),
    ]
    if blocked:
        bars.append(dict(date="2026-08-13", open=90, high=90, low=90, close=90, volume=1000))
    opening = 96 if blocked else 92
    bars.append(dict(date="2026-08-14", open=opening, high=98, low=opening, close=97, volume=1000))
    result = _evaluate_scenario(
        _scenario(), _normalize_bars(bars), market_rules=_rules(), params=PARAMS, max_hold_trading_days=3,
    )
    assert result["exit_at"] == "2026-08-14"
    assert result["exit_reason"] == ("stop_after_limit_down" if blocked else "stop_loss")
    assert result["exit_price"] == opening - 0.05


def test_historical_fill_rate_excludes_ambiguous_and_missing_results():
    samples = []
    for outcome in ["EXPIRED", "WIN", "UNRESOLVED", None]:
        row = {"selected": True, "diagnostics": [], "gap_pct": 2, "outcome": outcome,
               "evaluation_status": "evaluated" if outcome else "unevaluable",
               "filled_at": "2026-08-11" if outcome == "WIN" else None}
        samples.append({"symbol": "600001", "five_day_return_pct": 0,
                        "entries": dict.fromkeys("ABCDEFG", row)})
    result = summarize(samples)["G"]
    assert result["resolved_signals"] == 2
    assert result["historical_fill_pct"] == 50


def test_missed_limit_diagnostic_excludes_confirmation_day_and_expired_bars():
    bars = _normalize_bars([
        dict(date=f"2026-08-{day}", open=103, high=104, low=low, close=103, volume=1000)
        for day, low in [(11, 99), (12, 102), (13, 101), (14, 98)]
    ])
    diagnostic = _miss_diagnostics(_scenario(), bars, "2026-08-11")
    assert diagnostic["order_window_low"] == 101
    assert diagnostic["below_minimum_at_low"]


@pytest.mark.parametrize("variant", ["C", "D"])
def test_retests_without_resistance_cannot_create_formal_targets(variant):
    snapshot = _snapshot()
    evidence = AnchorBuildResult(anchors=[], atr=Decimal(1), structure_evidence={})
    scenario = _retest(snapshot, evidence, variant, snapshot.last_cash_price - Decimal("0.5"))
    assert scenario.role == ScenarioRole.OBSERVATION
    assert "NO_VALID_TARGET" in scenario.scenario_reason_codes
    assert scenario.stop_loss < scenario.entry_low
    assert not evidence.anchors


def test_reclaim_requires_next_session_fill_and_is_off_by_default():
    bars = _normalize_bars([
        dict(date=f"2026-08-{day}", open=99, high=102, low=98, close=101, volume=1000)
        for day in [11, 12, 13, 14, 17]
    ])
    kwargs = dict(market_rules=_rules(), params=PARAMS, max_hold_trading_days=2)
    assert _evaluate_scenario(_scenario(), bars, **kwargs)["outcome"] == "EXPIRED"
    result = _evaluate_scenario(_scenario(), bars, shadow_reclaim=True, **kwargs)
    assert result["confirmed_at"] == "2026-08-11"
    assert result["filled_at"] == "2026-08-12"
    assert result["net_return_pct"] is not None
    bars[1]["open"] = Decimal("94")
    bars[1]["low"] = Decimal("93")
    stopped = _evaluate_scenario(_scenario(), bars, shadow_reclaim=True, **kwargs)
    assert stopped["outcome"] == "INVALIDATED"
    assert stopped["filled_at"] is None


def test_shadow_baseline_identical_and_no_mutation():
    snapshot = _snapshot()
    before = snapshot.model_dump_json()
    original = evaluate_price_plan(snapshot, PARAMS)
    choices, _ = entry_candidates(snapshot)
    assert choices["A"] == next(
        (item for item in original.scenarios if item.role == ScenarioRole.PRIMARY), None,
    )
    assert snapshot.model_dump_json() == before
    assert evaluate_price_plan(snapshot, PARAMS) == original
    invalid = snapshot.model_copy(update={"price_scale_verified": False})
    rows = replay_entries(invalid, [])
    assert all(not row["selected"] and "PRICE_SCALE_UNVERIFIED" in row["diagnostics"]
               for row in rows.values())
    assert summarize([{"entries": rows}])["C"]["mean_net_pct"] is None


def test_shallow_pullback_and_breakout_require_independent_evidence():
    bars = [SimpleNamespace(close=Decimal("10"), low=Decimal("9.9"),
                            high=Decimal("10.3"), volume=100) for _ in range(21)]
    today = bars[-1]
    today.close = Decimal("10.5")
    today.high = Decimal("10.6")
    assert dict(_setups(bars, Decimal(1))) == {"C": Decimal("9.9")}
    today.volume = 150
    assert dict(_setups(bars, Decimal(1)))["D"] == Decimal("10.3")
    today.close = Decimal("12")
    assert not list(_setups(bars, Decimal(1)))


@pytest.mark.parametrize("debate, expected", [
    (None, "未收到评审记录"),
    ({"enabled": False}, "本轮未启用评审"),
    ({"success": True, "judge_decision": {}}, "缺少有效的分维度判决"),
    ({"enabled": True}, "评审尚未完成"),
])
def test_pending_review_explains_gap_without_granting_permission(debate, expected):
    artifact = evaluate_price_plan(_snapshot(), PARAMS)
    review = build_review_artifact(artifact, result=SimpleNamespace(debate=debate), tool_calls=[])
    assert review.review_status == "pending"
    assert review.conclusion.value == "insufficient"
    result = TradePlanResult(price_plan=artifact, review=review, execution_status="observe_only")
    assert expected in render_price_plan_markdown(result)
