"""Research-only isolated margin bracket feasibility, not venue execution."""
import math

def bracket(entry,side,atr,leverage=20,maintenance=.0025,atr_multiple=1.5,reward=2,buffer_fraction=.25,adverse_basis=.002,slippage=.0006):
    values=(entry,atr,leverage,maintenance,atr_multiple,reward,buffer_fraction,adverse_basis,slippage)
    if not all(math.isfinite(v) for v in values) or side not in (-1,1) or entry<=0 or atr<=0 or leverage<=1 or not 0<=maintenance<1/leverage or atr_multiple<=0 or reward<=0 or not 0<buffer_fraction<1 or min(adverse_basis,slippage)<0:
        raise ValueError("invalid assumptions")
    liq=entry*(side-1/leverage)/(side-maintenance)
    distance=atr*atr_multiple
    limit=abs(entry-liq)*(1-buffer_fraction)-entry*(adverse_basis+slippage)
    eligible=0<distance<=limit and entry-side*distance>0 and entry+side*distance*reward>0
    return {"research_eligible":eligible,"execution_eligible":False,"entry":entry,"modeled_liquidation":liq,
            "requested_stop_distance":distance,"maximum_stop_distance":limit,
            "stop":entry-side*distance if eligible else None,
            "target":entry+side*distance*reward if eligible else None,
            "reason":"within modeled buffer" if eligible else "incompatible volatility or bracket",
            "assumptions":{"maintenance":maintenance,"leverage":leverage,"buffer_fraction":buffer_fraction,"adverse_basis":adverse_basis,"slippage":slippage}}
