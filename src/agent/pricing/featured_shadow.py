"""Offline execution policies for featured picks. No account or order writes."""
from decimal import Decimal

from .backtest import _ceil_tick, _floor_tick
from .params import PRICE_PLAN_PARAMS_V1 as PARAMS


def pullback_limit(previous, atr, tick):
    """Price for a one-session shadow order, fixed before the next open."""
    if min(previous, atr, tick) <= 0:
        raise ValueError("positive cash price, ATR and tick required")
    return _floor_tick(previous - atr / 2, tick)


def first_session_entries(first, previous, atr, rising, tick):
    opening = first["open"]
    limit = pullback_limit(previous, atr, tick)
    result = dict.fromkeys("BCDE")
    if first["high"] != first["low"]:
        result["B"] = (0, opening)
        if first["low"] <= limit:
            result["C"] = (0, min(opening, limit))
    if abs(opening - previous) <= atr:
        result["E"] = result["B" if rising and opening <= previous + atr / 2 else "C"]
    return result


def entries(bars, previous, atr, ceiling, rising, tick):
    first = bars[0]
    result = first_session_entries(first, previous, atr, rising, tick)
    if first["close"] > ceiling and bars[1]["high"] != bars[1]["low"]:
        result["D"] = (1, bars[1]["open"])
    return result


def trade(bars, fill, horizon, atr, tick, original=False, *, stop_atr=None):
    if fill is None:
        return {"net": 0, "reason": "no_fill"}
    index, price = fill
    divisor = Decimal(10000)
    if not original:
        price = _ceil_tick(price * (1 + PARAMS.reference_buy_slippage_bps / divisor), tick)
    cost = price * (1 + PARAMS.reference_buy_cost_bps / divisor)
    high_close = max(price, bars[index]["close"])
    for offset, bar in enumerate(bars[index+1:], 2):
        reason = None
        if stop_atr is not None:
            stop = _floor_tick(price - stop_atr * atr, tick)
            if bar["low"] <= stop:
                reason, exit_price = "stop", min(stop, bar["open"])
        elif horizon == "trail":
            stop = high_close - Decimal("1.5") * atr
            target = price + 2 * atr
            if bar["low"] <= stop:
                reason, exit_price = "stop", min(stop, bar["open"])
            elif bar["high"] >= target:
                reason, exit_price = "target", target
            high_close = max(high_close, bar["close"])
        if not reason and offset >= (10 if horizon == "trail" else horizon):
            reason, exit_price = "timeout", bar["close"]
        if reason:
            if bar["high"] == bar["low"]:
                return None
            sale = _floor_tick(exit_price * (1 - PARAMS.reference_sell_slippage_bps / divisor), tick)
            proceeds = sale * (1 - PARAMS.reference_sell_cost_bps / divisor)
            return dict(net=float((proceeds / cost - 1) * 100), reason=reason,
                        buy=str(bars[index]["date"]), sell=str(bar["date"]),
                        entry=float(price), exit=float(sale))
    return None
