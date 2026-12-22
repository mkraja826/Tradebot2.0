"""Offline linear-contract sizing estimates; no exchange I/O."""
from decimal import Decimal, ROUND_DOWN

def estimate(equity, available_margin, price, stop_distance, contract_size,
             lot_step, min_lots, risk_fraction="0.01", leverage="20",
             fee_rate="0.0005", slippage_distance="0"):
    """All monetary inputs in the same settlement currency.
    contract_size is underlying units per lot; lot_step is in lots.
    Estimates are not liquidation or fill guarantees.
    """
    e,m,p,s,c,step,minimum,r,l,f,slip = map(lambda x: Decimal(str(x)),
        (equity,available_margin,price,stop_distance,contract_size,lot_step,
         min_lots,risk_fraction,leverage,fee_rate,slippage_distance))
    if not all(x.is_finite() for x in (e,m,p,s,c,step,minimum,r,l,f,slip)):
        raise ValueError("Nonfinite input")
    if min(e,p,s,c,step,minimum,r,l)<=0 or m<0 or f<0 or slip<0 or r>1 or l>20 or s>=p:
        raise ValueError("Invalid sizing input")
    budget=e*r
    # Conservative fee allowance for either direction at stop.
    per_lot_risk=c*(s+slip+f*(2*p+s+slip))
    per_lot_margin=c*p/l+c*f*(2*p+s+slip)
    raw=min(budget/per_lot_risk,m/per_lot_margin)
    lots=(raw/step).to_integral_value(rounding=ROUND_DOWN)*step
    if lots<minimum:
        lots=Decimal(0)
    return {"lots":lots,"risk_budget":budget,"estimated_stop_cost":lots*per_lot_risk,
            "gross_target":lots*c*s*3,"estimated_margin_with_fee_reserve":lots*per_lot_margin}
