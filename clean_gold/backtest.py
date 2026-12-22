"""Offline historical replay primitives; no exchange I/O."""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite

@dataclass(frozen=True)
class Bar:
    open_time: datetime
    close_time: datetime
    open: float
    high: float
    low: float
    close: float

def exit_on_bar(side, stop, target, bar):
    """Conservative stop-first assumption when both levels are touched.
    Gaps fill at the open for stops; targets receive no favorable improvement.
    """
    if side not in ("long","short"):
        raise ValueError("Invalid side")
    if not all(isfinite(x) and x>0 for x in (stop,target,bar.open,bar.high,bar.low,bar.close)):
        raise ValueError("Invalid price")
    if not bar.low<=min(bar.open,bar.close)<=max(bar.open,bar.close)<=bar.high:
        raise ValueError("Invalid OHLC")
    if (side=="long" and stop>=target) or (side=="short" and target>=stop):
        raise ValueError("Invalid bracket")
    if side=="long":
        if bar.open<=stop:return ("stop",bar.open)
        if bar.open>=target:return ("target",target)
        if bar.low<=stop:return ("stop",stop)
        if bar.high>=target:return ("target",target)
    else:
        if bar.open>=stop:return ("stop",bar.open)
        if bar.open<=target:return ("target",target)
        if bar.high>=stop:return ("stop",stop)
        if bar.low<=target:return ("target",target)
    return None

def net_pnl(side, entry, exit_price, lots, contract_size, fee_rate):
    if side not in ("long","short") or not all(isfinite(x) and x>0 for x in (entry,exit_price,lots,contract_size)) or not isfinite(fee_rate) or fee_rate<0:
        raise ValueError("Invalid PnL inputs")
    units=lots*contract_size
    gross=(exit_price-entry)*units*(1 if side=="long" else -1)
    fees=(entry+exit_price)*units*fee_rate
    return {"gross":gross,"fees":fees,"net":gross-fees}
