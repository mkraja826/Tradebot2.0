"""Pure protective order planner; no exchange writes."""
from decimal import Decimal,ROUND_FLOOR,ROUND_CEILING
from btc_v2_research.adaptive_exits import intelligent_stop,intelligent_profit

def plan(*,size,entry,mark,stop,target,favorable,atr,initial_risk,tick,aligned,flow=None,cost_fraction=.00178):
    q,e,m,old,tp,f,a,r,t=map(lambda x:Decimal(str(x)),(size,entry,mark,stop,target,favorable,atr,initial_risk,tick))
    if not all(x.is_finite() for x in (q,e,m,old,tp,f,a,r,t)) or not q or min(e,m,old,tp,f,a,r,t)<=0:
        raise ValueError("invalid protective state")
    side=1 if q>0 else -1
    base=dict(symbol="BTCUSD",side="sell" if side==1 else "buy",size=str(abs(q)),reduce_only=True)
    if side*(m-old)<=0:
        return dict(action="exit",reason="stop_crossed",orders=[dict(base,kind="market")])
    if side*(tp-m)<=0:
        return dict(action="exit",reason="target_crossed",orders=[dict(base,kind="market")])
    if q!=q.to_integral_value() or old%t or tp%t:
        raise ValueError("invalid contract lot or existing trigger tick")
    sl=intelligent_stop(side,float(e),float(old),float(f),float(a),float(r),cost_fraction=cost_fraction)
    profit=intelligent_profit(side,float(e),float(m),float(r),float(a),aligned,opposing_flow=flow)
    candidate=Decimal(str(sl["stop"]))
    candidate=(candidate/t).to_integral_value(rounding=ROUND_FLOOR if side==1 else ROUND_CEILING)*t
    candidate=max(old,candidate) if side==1 else min(old,candidate)
    if profit["exit_requested"] or side*(m-candidate)<=0:
        return dict(action="exit",reason="adaptive_exit",orders=[dict(base,kind="market")])
    if profit["target"] is not None:
        proposed=Decimal(str(profit["target"]))
        proposed=(proposed/t).to_integral_value(rounding=ROUND_CEILING if side==1 else ROUND_FLOOR)*t
        if proposed>0 and side*(proposed-e)>0:
            tp=proposed
    if side*(tp-m)<=0:
        return dict(action="exit",reason="target_crossed",orders=[dict(base,kind="market")])
    return dict(action="protect",reason=sl["reason"],orders=[dict(base,kind="stop",trigger=str(candidate)),dict(base,kind="take_profit",trigger=str(tp))])
