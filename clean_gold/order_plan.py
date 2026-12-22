"""Offline tick-aligned bracket planning; does not submit exchange orders."""
from decimal import Decimal, ROUND_CEILING

def plan(side, reference_price, atr, tick_size, multiplier="1.5"):
    p,a,t,m=(Decimal(str(x)) for x in (reference_price,atr,tick_size,multiplier))
    if side not in ("long","short") or not all(x.is_finite() and x>0 for x in (p,a,t,m)):
        raise ValueError("Invalid bracket inputs")
    if p%t:
        raise ValueError("Reference price must be tick aligned")
    distance=(a*m/t).to_integral_value(rounding=ROUND_CEILING)*t
    sign=1 if side=="long" else -1
    stop=p-sign*distance
    target=p+sign*3*distance
    if min(stop,target)<=0:
        raise ValueError("Invalid bracket price")
    return {"side":side,"reference_price":p,"stop_distance":distance,
            "stop":stop,"target":target,"reward_risk":Decimal(3),
            "execution_effect":"none"}
