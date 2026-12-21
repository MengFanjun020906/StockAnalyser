"""Close-only simulation of next-session featured picks. Never places orders."""
import json
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from statistics import mean
from types import SimpleNamespace

from sqlalchemy import select

from src.storage import StockDaily
from src.agent.pricing.anchors import calculate_atr
from src.agent.pricing.featured_shadow import first_session_entries, pullback_limit
from src.agent.pricing.backtest import _ceil_tick, _floor_tick
from src.agent.pricing.params import PRICE_PLAN_PARAMS_V1 as PARAMS
from .artifacts import decision_date_from_run_id
from .rules import ExitInstruction, buy_fees, sell_fees

FEATURED_BOOKS = ("C", "E")
TICK = Decimal("0.01")
logger = logging.getLogger(__name__)

LABELS = {"首选标的": "primary", "机会首选": "opportunity", "执行首选": "conditional", "可观察标的": "watch"}



def headlines(markdown):
    groups = {}
    secondary = False
    for line in markdown.splitlines():
        if line.startswith("## 三"):
            break
        if line.startswith("## 二"):
            secondary = True
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) >= 4 and cells[1] in LABELS:
            if secondary and cells[1] != "可观察标的":
                continue
            groups[LABELS[cells[1]]] = set(re.findall(r"(?<!\d)\d{6}(?!\d)", cells[2]))
    if groups:
        groups["featured"] = set().union(*(groups.get(key, set()) for key in ("primary", "opportunity", "conditional")))
        groups["headline"] = groups["featured"] | groups.get("watch", set())
    return groups


def completion_time(summary, stamp):
    """Shanghai wall time. Legacy records only establish end-of-day availability."""
    raw = summary.get("finished_at")
    if not raw or len(str(raw)) <= 10:
        return datetime.combine(stamp, time.max)
    completed = datetime.fromisoformat(raw)
    if completed.tzinfo:
        completed = completed.astimezone(timezone(timedelta(hours=8))).replace(tzinfo=None)
    if completed.date() < stamp:
        raise ValueError("completion before trace date")
    return completed


def _completion_in_window(summary, stamp, previous, day):
    completed = completion_time(summary, stamp)
    if datetime.combine(previous, time(9, 30)) <= completed < datetime.combine(day, time(9, 30)):
        return completed
    return None


def read_action(folder, selection):
    report = selection.get("final_report_json") or {}
    stages = (selection.get("selection_context") or {}).get("stages") or {}
    decisions = [report.get("judge_decision"), stages.get("judge_decision")]
    path = folder / "judge_decision.json"
    if path.exists():
        decisions.append(json.loads(path.read_text(encoding="utf-8")))
    actions = {(item.get("summary") or {}).get("final_action") for item in decisions if item}
    actions.discard(None)
    return actions.pop() if len(actions) == 1 else None


def read_focus(folder, selection, groups=None):
    report = selection.get("final_report_json") or {}
    focus = report.get("featured_picks")
    if focus is None:
        if groups is None:
            groups = headlines((folder / "final.md").read_text(encoding="utf-8"))
        positions = (report.get("portfolio_allocation") or {}).get("full", {}).get("positions_plan", [])
        by_code = {str(row.get("code")): row for row in positions}
        focus = [dict(by_code.get(code, {}), code=code) for code in sorted(groups.get("featured", []))]
    return focus


def focus_error(item, day):
    if not isinstance(item, dict):
        return "首选记录格式无效"
    code = str(item.get("code", ""))
    if not re.fullmatch(r"[0-9]{6}", code):
        return "标的代码无效"
    expiry = item.get("signal_valid_until")
    basis = item.get("quote_trade_date")
    try:
        expiry = date.fromisoformat(str(expiry)[:10]) if expiry else None
        basis = date.fromisoformat(str(basis)[:10]) if basis else None
    except ValueError:
        return code + " 有效期或行情日期无效"
    if expiry and expiry < day:
        return code + " 已过期"
    elif basis and basis >= day:
        return code + " 行情日期不早于模拟交易日"
    elif item.get("conflict"):
        return code + " 价格与失效条件冲突"
    return None


def signals(root, previous, day, skips=None):
    picks = {}
    completed_at = {}
    if not previous or not root.is_dir():
        return picks
    skips = skips if skips is not None else []
    for folder in sorted(root.iterdir()):
        stamp = decision_date_from_run_id(folder.name)
        if not stamp or not previous <= stamp <= day or not (folder / "stock_selection.json").exists():
            continue

        def skip(reason):
            skips.append(dict(run_id=folder.name, reason=reason))

        try:
            def read(name):
                return json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))
            summary = read("summary")
            completed = _completion_in_window(summary, stamp, previous, day)
            if completed is None:
                continue
            selection = read("stock_selection")
            if summary.get("success") is not True or selection.get("success") is not True:
                skip("报告未成功完成")
                continue
            if read_action(folder, selection) not in ("wait", "monitor", "open"):
                skip("裁决缺失、冲突或不允许参与")
                continue
            focus = read_focus(folder, selection)
            if not focus:
                skip("本次没有首选")
            for item in focus:
                error = focus_error(item, day)
                if error:
                    skip(error)
                else:
                    code = str(item["code"])
                    if code in picks and completed < completed_at[code]:
                        skip(code + " 重复，采用较新报告")
                        continue
                    if code in picks:
                        skips.append(dict(run_id=picks[code], reason=code + " 重复，采用较新报告"))
                    picks[code] = folder.name
                    completed_at[code] = completed
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            skip("报告文件不完整或日期无效")
            logger.warning("跳过不完整的选股记录 %s", folder.name)
    return picks


def plans(session, picks, bars, previous, day, book, outcomes=None):
    outcomes = outcomes if outcomes is not None else {}
    result = []
    for symbol, run_id in picks.items():
        outcomes[symbol] = "行情缺失或不可交易"
        bar = bars.get(symbol)
        if not bar or not bar.tradable or not 0 < bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
            continue
        outcomes[symbol] = "历史行情不足或不连续"
        history = list(reversed(session.execute(select(StockDaily).where(
            StockDaily.code == symbol, StockDaily.date < day
        ).order_by(StockDaily.date.desc()).limit(21)).scalars().all()))
        if len(history) < 21 or history[-1].date != previous:
            continue
        if any(not value or value <= 0 for row in history for value in (row.high, row.low, row.close)):
            continue
        daily = [SimpleNamespace(**{key: Decimal(str(getattr(row, key))) for key in ("high", "low", "close")})
                 for row in history]
        atr = calculate_atr(daily, PARAMS.atr_period)
        last = daily[-1].close
        if atr <= 0:
            continue
        rising = last > mean(row.close for row in daily[-20:]) and last > daily[-21].close
        first = {key: Decimal(str(getattr(bar, key))) for key in ("open", "high", "low")}
        fill = first_session_entries(first, last, atr, rising, TICK)[book]
        if not fill:
            if first["high"] == first["low"]:
                outcomes[symbol] = "全天同价，无法确认成交"
            elif book == "E" and abs(first["open"] - last) > atr:
                outcomes[symbol] = "开盘偏离过大，跳过当日"
            else:
                limit = pullback_limit(last, atr, TICK)
                outcomes[symbol] = f"未到回踩价 {limit:.2f}，最低 {first['low']:.2f}"
            continue
        price = _ceil_tick(fill[1] * (1 + PARAMS.reference_buy_slippage_bps / 10000), TICK)
        stop = _floor_tick(price - Decimal("1.5") * atr, TICK)
        if stop <= 0:
            outcomes[symbol] = "保护价无效"
            continue
        result.append(dict(symbol=symbol, run_id=run_id, source="featured_" + book,
                           entry_low=float(price), entry_high=float(price), stop_loss=float(stop),
                           target_1=None, valid_until=day.isoformat()))
    return result


def risk_size(quantity, price, stop, equity, day, symbol):
    while quantity > 0:
        sale = float(_floor_tick(Decimal(str(stop)) * (1 - PARAMS.reference_sell_slippage_bps / 10000), TICK))
        loss = (price - sale) * quantity + buy_fees(price * quantity, day) + sell_fees(sale * quantity, day)
        if loss <= equity * 0.005:
            break
        quantity -= 100
    return 0 if symbol.startswith("688") and quantity < 200 else quantity


def exit_order(position, bar):
    stop = float(position["stop_loss"])
    pending = float(position.get("last_price") or bar.open) <= stop
    hit = pending or bar.low <= stop
    price = bar.open if pending else min(stop, bar.open) if hit else bar.close
    price = _floor_tick(Decimal(str(price)) * (1 - PARAMS.reference_sell_slippage_bps / 10000), TICK)
    return ExitInstruction(position["quantity"], float(price), "stop_loss" if hit else "day_two_close", 0, False)
