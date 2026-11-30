"""Daily linear isolated-margin simulator; no broker interface."""
from dataclasses import dataclass
from math import sqrt
from statistics import mean,stdev
from btc_v2_research.strategy import decide

ALLOCATION, LEVERAGE = .20, 20

@dataclass(frozen=True)
class Costs:
    fee: float = .00059  # 5 bps taker plus 18% tax assumption
    slip: float = .0003
    maintenance: float = .0025
    # One daily rate observation times three settlements is an approximation.
    funding_periods: int = 3
    liquidation_first: bool = True

def summarize(curve, trades):
    returns=[y/x-1 for x,y in zip(curve,curve[1:])]
    peak=curve[0]
    dd=0
    for value in curve:
        peak=max(peak,value)
        dd=max(dd,1-value/peak)
    wins=[t["net"] for t in trades if t["net"]>0]
    losses=[-t["net"] for t in trades if t["net"]<0]
    streak=longest=0
    for t in trades:
        streak=streak+1 if t["net"]<0 else 0
        longest=max(longest,streak)
    n=len(trades)
    return {"return_pct":100*(curve[-1]/curve[0]-1),"trades":n,"drawdown_pct":100*dd,
            "profit_factor":sum(wins)/sum(losses) if losses else None,
            "expectancy_pct_of_entry_equity":100*mean(t["net"]/t["before"] for t in trades) if n else None,
            "win_pct":100*len(wins)/n if n else None,"max_consecutive_losses":longest,
            "liquidations":sum(t["exit"]=="liquidation" for t in trades),
            "liquidation_pct":100*sum(t["exit"]=="liquidation" for t in trades)/n if n else None,
            "daily_sharpe_zero_rf":sqrt(365)*mean(returns)/stdev(returns)
                                  if len(returns)>1 and stdev(returns)>0 else None}

def simulate(bars, feats, marks, rates, first, last, mode="adaptive",cost=Costs(),threshold=25, audit=None):
    cash=1.
    curve=[cash]
    trades=[]
    pos=None
    for i in range(first,last+1):
        b,prev,f=bars[i],bars[i-1],feats[i-1]
        if not f:
            raise ValueError("insufficient warmup")
        signal=decide(prev,f,threshold)
        if mode=="ema":
            signal={**signal,"side":1 if f["ema9"]>f["ema21"] else -1,"reason":"EMA crossover baseline"}
        elif mode!="adaptive":
            raise ValueError("unknown strategy")
        side=signal["side"]
        event={"day":str(b.day),"decision_day":str(prev.day),"signal":signal}
        if pos is None and side:
            entry=b.open*(1+side*cost.slip)
            margin=cash*ALLOCATION
            qty=margin*LEVERAGE/entry
            distance=signal["stop_distance"]
            pos=dict(side=side,entry=entry,qty=qty,margin=margin,before=cash,
                     stop=entry-side*distance,target=entry+side*distance*signal["reward_multiple"],
                     funding=0.,opened=str(b.day),fee=qty*entry*cost.fee)
            event["opened"]={**pos}
            cash-=pos["fee"]
        if pos:
            s,q,e=pos["side"],pos["qty"],pos["entry"]
            m=marks[b.day]
            # Solve margin + s*q*(mark-entry) + funding = maintenance*q*mark.
            liq=(s*q*e-pos["margin"]-pos["funding"])/(q*(s-cost.maintenance))
            adverse=m["low"] if s==1 else m["high"]
            liquid=s*(adverse-liq)<=0
            stop,target=pos["stop"],pos["target"]
            stop_hit=b.low<=stop if s==1 else b.high>=stop
            target_hit=b.high>=target if s==1 else b.low<=target
            exit_kind=None
            if s*(m["open"]-liq)<=0:
                exit_kind="liquidation"
            elif s*(b.open-stop)<=0:
                exit_kind,px="gap_stop",b.open
            elif s*(b.open-target)>=0:
                exit_kind,px="target",target
            elif liquid and (cost.liquidation_first or not stop_hit):
                exit_kind="liquidation"
            elif stop_hit:
                exit_kind,px="stop",stop
            elif target_hit:
                exit_kind,px="target",target
            elif i==last:
                exit_kind,px="end_of_window",b.close
            event.update(liquidation_mark=liq,stop=stop,target=target)
            # Approximate settlement for positions carried to today's close only.
            if exit_kind in (None,"end_of_window"):
                payment=-s*q*m["close"]*rates[b.day]*cost.funding_periods
                pos["funding"]+=payment
                cash+=payment
            if exit_kind:
                if exit_kind=="liquidation":
                    cash-=pos["margin"]+pos["funding"]
                else:
                    px*=1-s*cost.slip
                    cash+=s*q*(px-e)-cost.fee*q*px
                trades.append({"opened":pos["opened"],"closed":str(b.day),"exit":exit_kind,
                               "before":pos["before"],"net":cash-pos["before"]})
                event["closed"]=trades[-1]
                pos=None
            else:
                # Trail only after this close; the new stop first applies tomorrow.
                if s*(b.close-e)>feats[i]["atr"]:
                    next_stop=b.close-s*feats[i]["atr"]
                    pos["stop"]=max(stop,next_stop,e) if s==1 else min(stop,next_stop,e)
                event["next_stop"]=pos["stop"]
        curve.append(cash if pos is None else cash+pos["side"]*pos["qty"]*(marks[b.day]["close"]-pos["entry"]))
        if audit:
            audit(event)
    return summarize(curve,trades),curve,trades
