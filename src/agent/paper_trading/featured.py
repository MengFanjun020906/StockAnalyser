"""Close-only simulation of next-session featured picks. Never places orders."""
import json
import logging
import re
from decimal import Decimal
from statistics import mean
from types import SimpleNamespace

from sqlalchemy import select

from src.storage import StockDaily
from src.agent.pricing.anchors import calculate_atr
from src.agent.pricing.featured_shadow import first_session_entries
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


def signals(root, previous, day):
    picks = {}
    if not previous or not root.is_dir():
        return picks
    for folder in sorted(root.iterdir()):
        stamp = decision_date_from_run_id(folder.name)
        if not stamp or not previous <= stamp < day or not (folder / "stock_selection.json").exists():
            continue
        try:
            def read(name):
                return json.loads((folder / (name + ".json")).read_text(encoding="utf-8"))
            if read("summary").get("success") is not True or read("stock_selection").get("success") is not True:
                continue
            if read("judge_decision")["summary"]["final_action"] not in ("wait", "monitor", "open"):
                continue
            groups = headlines((folder / "final.md").read_text(encoding="utf-8"))
            for code in sorted(groups.get("featured", [])):
                picks[code] = folder.name
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            logger.warning("跳过不完整的选股记录 %s", folder.name)
    return picks


def plans(session, picks, bars, previous, day, book):
    result = []
    for symbol, run_id in picks.items():
        bar = bars.get(symbol)
        if not bar or not bar.tradable or not 0 < bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
            continue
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
            continue
        price = _ceil_tick(fill[1] * (1 + PARAMS.reference_buy_slippage_bps / 10000), TICK)
        stop = _floor_tick(price - Decimal("1.5") * atr, TICK)
        if stop <= 0:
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
