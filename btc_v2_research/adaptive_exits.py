"""Research-only exit proposals evaluated on completed observations."""
import math
from btc_v2_research.intraday_risk import bracket

def initial_stop(entry, side, atr, structure=None):
    plan=bracket(entry,side,atr)
    if not plan.get("research_eligible"):
        return plan
    stop=plan["stop"]
    if structure is not None:
        if not math.isfinite(structure) or structure<=0 or side*(entry-structure)<=0:
            raise ValueError("invalid protective structure")
        candidate=structure-side*.25*atr
        stop=max(stop,candidate) if side==1 else min(stop,candidate)
    return dict(plan,stop=stop,initial_risk=abs(entry-stop),execution_eligible=False)

def intelligent_stop(side, entry, stop, favorable, atr, initial_risk, cost_fraction=.002):
    if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (entry,stop,favorable,atr,initial_risk)) or not math.isfinite(cost_fraction) or cost_fraction<0:
        raise ValueError("invalid stop inputs")
    gain=side*(favorable-entry)/initial_risk
    proposed=stop
    reason="hold"
    if gain>=1.5:
        candidate=entry+side*entry*cost_fraction
        if candidate>0 and side*(favorable-candidate)>0 and side*(candidate-proposed)>0:
            proposed=candidate
            reason="cost_adjusted_profit_lock"
    if gain>=2:
        candidate=favorable-side*1.5*atr
        if candidate>0 and side*(candidate-proposed)>0:
            proposed=candidate
            reason="atr_trail"
    return dict(stop=proposed,reason=reason,execution_eligible=False)

def intelligent_profit(side,entry,close,initial_risk,atr,trend_aligned,opposing_flow=None):
    if side not in (-1,1) or not all(math.isfinite(x) and x>0 for x in (entry,close,initial_risk,atr)):
        raise ValueError("invalid profit inputs")
    if opposing_flow is not None and (not math.isfinite(opposing_flow) or not -1<=opposing_flow<=1):
        raise ValueError("invalid flow ratio")
    gain=side*(close-entry)/initial_risk
    reward=3 if trend_aligned else 2
    target=entry+side*max(reward*initial_risk,2*atr)
    if not math.isfinite(target) or target<=0:
        return dict(target=None,exit_requested=False,reason="invalid_target_hold",execution_eligible=False)
    exit_requested=gain>=1 and not trend_aligned and opposing_flow is not None and side*opposing_flow<=-.2
    return dict(target=target,exit_requested=exit_requested,reason="momentum_deterioration" if exit_requested else "adaptive_target",execution_eligible=False)
