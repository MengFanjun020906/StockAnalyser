"""One-session paper orders explicitly approved in a scheduled selection."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, time, timedelta
from math import isfinite

from src.agent.regime import market_blocks_open
from src.backtest.calendar import CnTradingCalendar, TradingCalendarError
from . import featured

SOURCE = "daily_conditional"
TRIGGERS = {"次日开盘价在观察区间内": "open", "次日收盘价在观察区间内": "close"}
_PRICE = r"([0-9]{1,6}(?:\.[0-9]{1,2})?)"


def adjacent_session(day: date, *, previous: bool) -> date:
    """Check only the necessary dates near the exchange calendar's coverage boundary."""
    calendar = CnTradingCalendar(allow_fallback=False)
    if calendar.fallback_used or not calendar.is_session(day):
        raise TradingCalendarError("交易日历无法确认当日")
    step = timedelta(days=-1 if previous else 1)
    for _ in range(31):
        day += step
        if calendar.is_session(day):
            return day
    raise TradingCalendarError("交易日历无法确认相邻交易日")


def _positive(value):
    return type(value) in (int, float) and isfinite(value) and value > 0


def _levels(plan):
    # Reject free-form qualifiers, alternative ranges and percentages.
    zone = re.fullmatch(rf"{_PRICE}元?[-–—~～至]{_PRICE}元?", str(plan.get("entry_zone")).replace(" ", ""))
    stop = re.fullmatch(rf"(?:跌破)?{_PRICE}元?", str(plan.get("stop")).strip())
    target = re.fullmatch(rf"{_PRICE}元?(?:止盈)?", str(plan.get("target")).strip())
    if not (zone and stop and target):
        return None
    low, high = map(float, zone.groups())
    loss, profit = float(stop[1]), float(target[1])
    if not 0 < loss < low <= high < profit:
        return None
    return dict(entry_low=low, entry_high=high, stop_loss=loss, target_1=profit)


def approved_orders(report):
    """A wait verdict alone never grants approval. All three stages must agree."""
    account = (report.get("selection_context") or {}).get("account_summary") or {}
    market = report.get("market_regime") or {}
    judge = report.get("judge_decision") or {}
    verdict, full = judge.get("summary") or {}, judge.get("full") or {}
    allocation = report.get("portfolio_allocation") or {}
    codes = full.get("approved_paper_codes")
    cap = account.get("paper_cap_pct")
    if (
        account.get("paper_book") != "A" or not _positive(account.get("available_cash"))
        or not account.get("paper_session") or not account.get("paper_basis")
        or not _positive(cap) or not isinstance(codes, list) or not codes
        or not market.get("regime") or market["regime"] == "unknown" or market_blocks_open(market)
        or (report.get("pricing_agent") or {}).get("status") not in {"ok", "partial"}
        or judge.get("status") != "ok" or verdict.get("primary_plan_verdict") != "accept"
        or verdict.get("final_action") != "wait" or full.get("required_plan_changes")
        or verdict.get("next_step") in {"stop_no_trade", "request_user_input", "rerun_candidate_discovery"}
        or full.get("winner") not in {"primary", "mixed"}
        or allocation.get("status") != "ok" or (allocation.get("summary") or {}).get("portfolio_action") != "wait"
    ):
        return []
    positions = (allocation.get("full") or {}).get("positions_plan") or []
    if not isinstance(positions, list):
        return []
    if (allocation.get("full") or {}).get("market_regime_constraint"):
        cap = min(cap, 5.0)
    orders = []
    for row in positions:
        if not isinstance(row, dict):
            continue
        code = row.get("code")
        if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code) or codes.count(code) != 1:
            continue
        if sum(isinstance(x, dict) and x.get("code") == code for x in positions) != 1:
            continue
        research = (report.get("opportunity_plans") or {}).get(code) or {}
        decision = (report.get("decision_plans") or {}).get(code) or {}
        pct = row.get("paper_position_pct")
        trigger = research.get("trigger")
        if (
            row.get("action") != "wait" or row.get("execution_mode") != "conditional_open"
            or code in (account.get("paper_holdings") or []) or research.get("pricing_mode") != "conditional_open"
            or research.get("pricing_status") not in {"ok", "partial"}
            or decision.get("mode") != "conditional_open" or decision.get("conflict")
            or research.get("status") != "conditional" or research.get("missing") or research.get("invalid")
            or not isinstance(trigger, str) or trigger not in TRIGGERS
            or row.get("entry_condition") != trigger or row.get("stop_loss_condition") != research.get("stop")
            or row.get("take_profit_condition") != research.get("target")
            or not _positive(pct) or pct > min(cap, 100)
            or str(decision.get("quote_trade_date"))[:10] != account["paper_basis"]
        ):
            continue
        levels = _levels(research)
        if not levels:
            continue
        expiries = [str(expiry)[:10] for expiry in (
            row.get("signal_valid_until"), decision.get("signal_valid_until"), research.get("signal_valid_until")
        ) if expiry]
        try:
            if any(date.fromisoformat(expiry).isoformat() < account["paper_session"] for expiry in expiries):
                continue
        except ValueError:
            continue
        orders.append(dict(
            **levels, symbol=code, trigger=trigger, ai_position_pct=pct,
            quote_trade_date=decision["quote_trade_date"],
            valid_until=account["paper_session"],
        ))
    return orders


def order_lines(orders, labels):
    if not orders:
        return []
    return [f"**获批模拟条件单 · 仅 {orders[0]['valid_until']} 有效，未成交即失效**", ""] + [
        f"- **{labels[o['symbol']]}**　{o['trigger']}（{o['entry_low']:.2f}–{o['entry_high']:.2f} 元），"
        f"模拟仓位上限 {o['ai_position_pct']:g}%，止损 {o['stop_loss']:.2f} 元，止盈 {o['target_1']:.2f} 元。"
        for o in orders
    ] + [""]


def session_plans(root, day, skips):
    """Use only the latest completed scheduled decision before this open."""
    if not root.is_dir():
        return []
    try:
        previous = adjacent_session(day, previous=True)
    except TradingCalendarError:
        skips.append(dict(reason="无法确认相邻交易日，跳过次日模拟条件单"))
        return []
    latest = None
    for folder in sorted(root.glob("*-trace-daily-selection-*")):
        if not previous.strftime("%Y%m%d") <= folder.name[:8] <= day.strftime("%Y%m%d"):
            continue
        try:
            summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
            if summary.get("source") != "daily_selection":
                continue
            if not isinstance(summary.get("finished_at"), str) or len(summary["finished_at"]) <= 10:
                skips.append(dict(run_id=folder.name, reason="定时报告缺少精确完成时间"))
                continue
            completed = featured.completion_time(summary, previous)
            if not datetime.combine(previous, time(15)) <= completed < datetime.combine(day, time(9, 30)):
                continue
            if latest is None or completed >= latest[0]:
                latest = completed, folder, summary
        except (OSError, ValueError, AttributeError, TypeError):
            skips.append(dict(run_id=folder.name, reason="定时报告完成时间无法核实"))
    if latest is None:
        return []
    _, folder, summary = latest
    plans = []
    try:
        selection = json.loads((folder / "stock_selection.json").read_text(encoding="utf-8"))
        report = selection.get("final_report_json") or {}
        saved = report.get("paper_orders")
        if not saved:
            if "paper_orders" in report:
                prefix = "暂时观望，" if report.get("entry_status") == "watch_only" else ""
                skips.append(dict(run_id=folder.name, reason=prefix + "定时选股没有获批的次日模拟条件单"))
            return []
        if (summary.get("success") is not True or selection.get("success") is not True
                or featured.read_action(folder, selection) != "wait" or saved != approved_orders(report)):
            skips.append(dict(run_id=folder.name, reason="模拟条件单与报告或裁决不一致"))
            return []
        for order in saved:
            if (date.fromisoformat(str(order["quote_trade_date"])[:10]) != previous
                    or order["valid_until"] != day.isoformat()):
                skips.append(dict(run_id=folder.name, reason=order["symbol"] + " 行情过期或条件单失效"))
                continue
            plans.append(dict(**order, run_id=folder.name, source=SOURCE, ai_action="wait", target_1_exit_ratio=1.0))
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        skips.append(dict(run_id=folder.name, reason="无法核实模拟条件单"))
        return []
    return plans


def fill(plan, bar):
    if (not bar.tradable or not all(isfinite(x) for x in (bar.open, bar.high, bar.low, bar.close, bar.volume))
            or not 0 < bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
            or bar.low == bar.high):
        return None, "日线异常或全天同价"
    opening = TRIGGERS[plan["trigger"]] == "open"
    if not opening and bar.low <= plan["stop_loss"]:
        return None, "收盘确认前已触及止损"
    price = bar.open if opening else bar.close
    if not plan["entry_low"] <= price <= plan["entry_high"]:
        return None, ("开盘价" if opening else "收盘价") + "未进入获批区间"
    return price, ""
