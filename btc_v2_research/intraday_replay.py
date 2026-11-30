"""Research-only replay. Funding is a scenario, not observed settlement."""
from btc_v2_research.intraday_signals import SignalCache
from btc_v2_research.intraday_risk import bracket
from btc_v2_research.replay import summarize
from btc_v2_research.adaptive_exits import initial_stop,intelligent_stop,intelligent_profit

CANDIDATES=("continuation","breakout_retest","sweep_reversal")
EXPERIMENTS=("v2_a","v2_b","v2_c")

def candidate_side(context,candidate):
    signals=context.get("candidates",{})
    if candidate in CANDIDATES:
        return signals.get(candidate,0)
    r=context.get("regime",{})
    trend=r.get("trend")
    side=signals.get("continuation",0)
    if candidate=="v2_a":
        return side if (side==1 and trend=="bullish") or (side==-1 and trend=="bearish") else 0
    if candidate=="v2_b":
        return -1 if side==-1 and trend=="bearish" else 0
    if candidate=="v2_c":
        return signals.get("sweep_reversal",0) if trend=="range_or_weak" and r.get("volatility")=="low" else 0
    raise ValueError("unknown candidate")


def simulate(five,fifteen,hour,marks,candidate,start,end,fee=.00059,slip=.0003,funding_8h=.0001,feature_evaluator=None,adaptive_exits=False,exit_flow=None):
    if candidate not in CANDIDATES+EXPERIMENTS+("flow_breakout","weighted_regime") or start>=end or min(fee,slip,funding_8h)<0:
        raise ValueError("invalid scenario")
    if candidate in ("flow_breakout","weighted_regime") and feature_evaluator is None:
        raise ValueError("historical feature evaluator required")
    from btc_v2_research.weighted_qa import WeightedQA
    qa=WeightedQA() if candidate=='weighted_regime' else None
    exit_updates={}
    feature_rejections={}
    signals=SignalCache(five,fifteen,hour)
    cash=1.
    curve=[cash]
    trades=[]
    rejected=0
    pos=None
    mark={r["time"]:r for r in marks}
    rows=[r for r in five if start<=r["time"]<end]
    if [r["time"] for r in rows]!=list(range(start,end,300)):
        raise ValueError("incomplete evaluation window")
    for i,b in enumerate(rows):
        t=b["time"]
        m=mark[t]
        o,h,l,c=(float(b[k]) for k in ("open","high","low","close"))
        if pos is None and cash>0:
            s=signals.signal(t)
            if candidate in ("flow_breakout","weighted_regime"):
                decision=feature_evaluator(s,t)
                if qa is not None:
                    qa.record(decision)
                side=decision["side"]
                s=dict(s,flow_decision=decision)
                if not side:
                    reason=decision.get("reason","confirmation_failed")
                    feature_rejections[reason]=feature_rejections.get(reason,0)+1
            else:
                side=candidate_side(s,candidate)
            if side:
                e=o*(1+side*slip)
                structure=s.get("checks",{}).get("prior_low" if side==1 else "prior_high")
                if structure is not None and (structure<=0 or side*(e-structure)<=0):
                    structure=None
                risk=initial_stop(e,side,s["atr"],structure=structure) if adaptive_exits else bracket(e,side,s["atr"])
                if risk["research_eligible"]:
                    margin=cash*.2
                    q=margin*20/e
                    pos=dict(side=side,entry=e,qty=q,margin=margin,before=cash,opened=t,stop=risk["stop"],target=risk["target"],funding=0.,entry_fee=q*e*fee,entry_reference=o,entry_context=s)
                    if adaptive_exits:
                        pos.update(initial_risk=abs(e-risk["stop"]),favorable=e,exit_pending=False,exit_updates=0)
                    cash-=q*e*fee
                else:
                    rejected+=1
        if pos:
            s,q,e=pos["side"],pos["qty"],pos["entry"]
            liq=(s*q*e-pos["margin"]-pos["funding"])/(q*(s-.0025))
            stop,target=pos["stop"],pos["target"]
            adverse=float(m["low" if s==1 else "high"])
            kind=None
            if s*(float(m["open"])-liq)<=0:
                kind="liquidation"
            elif s*(o-stop)<=0:
                kind,px="gap_stop",o
            elif adaptive_exits and pos["exit_pending"]:
                kind,px="momentum_exit",o
            elif s*(adverse-liq)<=0:
                kind="liquidation"
            elif s*((l if s==1 else h)-stop)<=0:
                kind,px="stop",stop
            elif s*((h if s==1 else l)-target)>=0:
                kind,px="target",target
            elif i==len(rows)-1:
                kind,px="end_of_window",c
            if kind:
                exit_fee=0.
                exit_slippage=0.
                if kind=="liquidation":
                    gross=-pos["margin"]-pos["funding"]
                    cash+=gross
                else:
                    reference=px
                    px*=1-s*slip
                    exit_fee=q*px*fee
                    exit_slippage=q*abs(px-reference)
                    gross=s*q*(px-e)
                    cash+=gross-exit_fee
                trades.append({"opened":pos["opened"],"closed":t,"exit":kind,"before":pos["before"],"net":cash-pos["before"],"side":s,"entry":e,"quantity":q,"entry_fee":pos["entry_fee"],"exit_fee":exit_fee,"funding_payment":pos["funding"],"entry_slippage":q*abs(e-pos["entry_reference"]),"exit_slippage":exit_slippage,"gross_after_slippage":gross,"entry_context":pos["entry_context"],"stop":stop,"target":target,"modeled_liquidation":liq})
                pos=None
            elif (t+300)%28800==0:
                payment=-q*float(m["close"])*funding_8h
                pos["funding"]+=payment
                cash+=payment
        if adaptive_exits and pos is not None:
            context=signals.signal(t+300)
            atr=context.get("atr")
            if atr is not None and atr>0:
                pos["favorable"]=max(pos["favorable"],h) if s==1 else min(pos["favorable"],l)
                stop_plan=intelligent_stop(s,e,pos["stop"],pos["favorable"],atr,pos["initial_risk"],cost_fraction=2*(fee+slip))
                aligned=context.get("regime",{}).get("trend")==("bullish" if s==1 else "bearish")
                flow_ratio=exit_flow(t+300) if exit_flow is not None else None
                flow_key='exit_flow_available' if flow_ratio is not None else 'exit_flow_unavailable'
                exit_updates[flow_key]=exit_updates.get(flow_key,0)+1
                profit=intelligent_profit(s,e,c,pos["initial_risk"],atr,aligned,opposing_flow=flow_ratio)
                pos["stop"]=stop_plan["stop"]
                if profit["target"] is not None:
                    pos["target"]=profit["target"]
                pos["exit_pending"]=profit["exit_requested"]
                pos["exit_updates"]+=1
                for reason in (stop_plan["reason"],profit["reason"]):
                    exit_updates[reason]=exit_updates.get(reason,0)+1
        curve.append(cash if pos is None else cash+pos["side"]*pos["qty"]*(float(m["close"])-pos["entry"]))
        if cash<=0 or curve[-1]<=0:
            raise ValueError("scenario equity exhausted")
    return {**summarize(curve,trades),"candidate":candidate,"adaptive_exits":adaptive_exits,"entry_qa":qa.report() if qa is not None else None,"exit_update_counts":exit_updates,"risk_rejections":rejected,"feature_rejections":feature_rejections,"funding_assumption":"adverse both sides","ambiguous_bar_policy":"liquidation then stop then target","sharpe_note":"daily_sharpe_zero_rf omitted for intraday data","daily_sharpe_zero_rf":None},trades
