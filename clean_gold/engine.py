"""Pure offline Gold EMA decision preview. Never submits orders."""
from .strategy import direction, eligible, bracket
from .indicators import snapshot
from .sizing import estimate

def preview(*, frames, bar_open, bar_close, last_trade_date, flat,
            equity, available_margin, reference_price, contract_size,
            lot_step, min_lots, risk_fraction="0.01", leverage="20",
            atr_multiplier=1.5, fee_rate="0.0005", slippage_distance="0"):
    if bar_open.tzinfo is None or bar_close.tzinfo is None or bar_open >= bar_close:
        raise ValueError("Invalid execution bar")
    if not eligible(bar_close, last_trade_date, flat):
        return {"status":"ineligible"}
    data = snapshot(frames, bar_open)
    if data is None:
        return {"status":"insufficient_history"}
    pairs, atr_value = data
    side = direction(pairs)
    if side is None:
        return {"status":"no_direction"}
    if atr_value is None or atr_value <= 0:
        return {"status":"invalid_atr"}
    stop, target = bracket(side, float(reference_price), atr_value, atr_multiplier)
    sizing = estimate(equity, available_margin, reference_price,
                      abs(float(reference_price)-stop), contract_size,
                      lot_step, min_lots, risk_fraction, leverage,
                      fee_rate, slippage_distance)
    return {"status":"preview" if sizing["lots"]>0 else "insufficient_size",
            "side":side,"reference_price":reference_price,"atr":atr_value,
            "indicative_stop":stop,"indicative_target":target,"sizing":sizing,
            "execution_effect":"none"}
