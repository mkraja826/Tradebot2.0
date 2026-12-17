"""M25 isolated chronological OHLC replay; no order or broker interfaces.

One independent portfolio per family. A completed bar informs decisions for
the next bar, never an earlier fill. Historical prices are reference prices,
not confirmed executable quotes or mark-trigger evidence.
"""
from dataclasses import dataclass, replace, asdict
from contextlib import closing
from pathlib import Path
from math import floor
import sqlite3, json
from .contracts import Position, Decision, finite
from .arbitration import REGISTRY, FAMILIES
from .vwap_mean_reversion import TradePrint

STEP=300
VERSION="gold-v23-backtest.1"
EPS=1e-8
PLANNERS={f:(v,p) for f,v,_,p in REGISTRY}

@dataclass(frozen=True)
class Bar:
    start:int
    open:float
    high:float
    low:float
    close:float
    volume:float
    # None = no verified complete trade tape. Empty tuple = verified no prints.
    prints:tuple[TradePrint,...]|None=None
    @property
    def end(self): return self.start+STEP

@dataclass(frozen=True)
class Config:
    environment:str
    symbol:str
    initial_equity:float
    risk_fraction:float
    margin_fraction:float
    leverage:float
    tick:float
    contract_units:float
    max_contracts:int
    commission_bps:float
    half_spread_bps:float
    slippage_bps:float
    funding_bps_per_8h:float
    history_bars:int=720
    def validate(self):
        if (self.environment!="delta_india_demo" or self.symbol!="XAUTUSD"
            or not finite(self.initial_equity,self.risk_fraction,self.margin_fraction,self.leverage,
                self.tick,self.contract_units,self.commission_bps,self.half_spread_bps,
                self.slippage_bps,self.funding_bps_per_8h)
            or min(self.initial_equity,self.tick,self.contract_units)<=0
            or not 0<self.risk_fraction<=1 or not 0<self.margin_fraction<=1
            or not 1<=self.leverage<=20 or type(self.max_contracts) is not int or self.max_contracts<1
            or not 64<=self.history_bars<=2880 or type(self.history_bars) is not int
            or min(self.commission_bps,self.half_spread_bps,self.slippage_bps,self.funding_bps_per_8h)<0
            or max(self.commission_bps,self.half_spread_bps+self.slippage_bps,self.funding_bps_per_8h)>=10000):
            raise ValueError("invalid_demo_replay_config")
    def fill(self,price,side): return price*(1+side*(self.half_spread_bps+self.slippage_bps)/10000)
    def fee(self,price,units): return price*units*self.commission_bps/10000
    def funding(self,entry,units,seconds):
        # Explicit conservative positive cost for both directions, not actual settlement.
        return entry*units*self.funding_bps_per_8h/10000*seconds/28800
    def cost_per_unit(self,price):
        return price*(2*(self.commission_bps+self.half_spread_bps+self.slippage_bps)+self.funding_bps_per_8h)/10000

@dataclass(frozen=True)
class Signal:
    family:str
    setup:object
    regime:str

@dataclass
class Active:
    position:Position
    signal:Signal
    signal_at:int
    opened:int
    entry_fee:float
    entry_reference:float
    bars:int=0
    best_close:float=0.
    extreme:float=0.
    since_progress:int=0
    mfe:float=0.
    mae:float=0.
    peak:float=float("-inf")
    amendments:tuple=()
    pending_close:str|None=None

def valid_bar(b):
    if not isinstance(b,Bar) or type(b.start) is not int or b.start<=0 or b.start%STEP:
        return False
    if not finite(b.open,b.high,b.low,b.close,b.volume) or b.volume<0 or not 0<b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high:
        return False
    if b.prints is not None:
        if type(b.prints) is not tuple:return False
        last=b.start
        for t in b.prints:
            if not isinstance(t,TradePrint) or type(t.timestamp) is not int or not last<=t.timestamp<b.end or not finite(t.price,t.units) or min(t.price,t.units)<=0:
                return False
            last=t.timestamp
    return True

def load_archive(path,*,start,end,as_of):
    """Only archived XAUTUSD completed 5m bars. Explicit start-time semantics."""
    if type(as_of) is not int or any(type(x) is not int or x%STEP for x in (start,end)) or not 0<start<end<=as_of:
        raise ValueError("invalid_archive_window")
    p=Path(path).absolute()
    if not p.is_file() or p.is_symlink():raise ValueError("archive_unavailable")
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=5)) as db:
        db.execute("PRAGMA query_only=ON")
        rows=db.execute("SELECT stamp,payload FROM samples WHERE symbol=? AND series=? AND stamp>=? AND stamp<? ORDER BY stamp",
            ("XAUTUSD","candle:5m",start,end))
        bars=[]
        for ts,raw in rows:
            x=json.loads(raw)
            if x["time"]!=ts:raise ValueError("archive_timestamp_mismatch")
            bars.append(Bar(ts,*(x[k] for k in ("open","high","low","close","volume"))))
    if len(bars)!=(end-start)//STEP or not bars or bars[0].start!=start or bars[-1].end!=end:
        raise ValueError("archive_gap_or_missing_boundary")
    validate(bars)
    return tuple(bars)

def validate(bars):
    prior=None
    for b in bars:
        if not valid_bar(b) or prior is not None and prior.end!=b.start:
            raise ValueError("invalid_or_noncontiguous_bars")
        prior=b
    if prior is None:raise ValueError("empty_replay")

def units(p,c):return p.plan.contracts*c.contract_units

def net_at(a,price,ts,c):
    p=a.position;u=units(p,c)
    out=c.fill(price,-p.plan.side)
    return p.plan.side*(out-p.fill)*u-a.entry_fee-c.fee(out,u)-c.funding(p.fill,u,max(0,ts-a.opened),)

def observe(a,price,ts,c):
    p=a.position;u=units(p,c)
    move=p.plan.side*(c.fill(price,-p.plan.side)-p.fill)*u
    a.mfe=max(a.mfe,move);a.mae=max(a.mae,-move)
    a.peak=max(a.peak,net_at(a,price,ts,c))

def close(a,price,ts,reason,c):
    p=a.position;s=p.plan.side;u=units(p,c)
    out=c.fill(price,-s);fee=c.fee(out,u);fund=c.funding(p.fill,u,ts-a.opened)
    gross=s*(out-p.fill)*u;net=gross-a.entry_fee-fee-fund
    a.mfe=max(a.mfe,gross);a.mae=max(a.mae,-gross);a.peak=max(a.peak,net)
    return dict(family=p.plan.family,version=p.plan.version,side=s,regime=a.signal.regime,
        signal_at=a.signal_at,opened_at=a.opened,closed_at=ts,entry=p.fill,exit=out,contracts=p.plan.contracts,
        initial_stop=p.plan.stop,initial_target=p.plan.target,final_stop=p.current_stop,final_target=p.current_target,
        gross_usd=gross,net_usd=net,fees_usd=a.entry_fee+fee,funding_usd=fund,
        modeled_adverse_execution_usd=s*((p.fill-a.entry_reference)+(price-out))*u,
        mfe_usd=a.mfe,mae_usd=a.mae,peak_net_usd=a.peak,giveback_usd=max(0.,a.peak-net),
        capture_fraction=net/a.peak if a.peak>EPS else None,exit_reason=reason,amendments=a.amendments)

def open_position(signal,plan,b,signal_at,equity,c):
    s=plan.side;fill=c.fill(b.open,s)
    if not plan.family==signal.family or not s*(fill-plan.stop)>0 or not s*(plan.target-fill)>0:
        return None
    # Originating range/reversal geometry must survive gap and fill adjustment.
    edge=None
    if hasattr(plan,"range_high"):edge=plan.range_high if s==1 else plan.range_low
    if hasattr(plan,"compression_high"):edge=plan.compression_high if s==1 else plan.compression_low
    if hasattr(plan,"reversal_extreme"):edge=plan.reversal_extreme
    if edge is not None and s*(fill-edge)<=0:return None
    # Conservative modeled stop fill + commissions + funding reserve.
    stop_fill=c.fill(plan.stop,-s)
    unit_risk=(s*(fill-stop_fill)+c.fee(fill,1)+c.fee(stop_fill,1)+c.funding(fill,1,28800))*c.contract_units
    unit_margin=fill*c.contract_units/c.leverage+c.fee(fill,c.contract_units)
    reward=(s*(c.fill(plan.target,-s)-fill)-c.fee(fill,1)-c.fee(c.fill(plan.target,-s),1)-c.funding(fill,1,28800))*c.contract_units
    minimum_rr=1.3 if plan.family in ("mark_volatility_expansion","mark_vwap_mean_reversion") else 1.5
    if not finite(unit_risk,unit_margin,reward) or min(unit_risk,unit_margin,reward)<=0 or reward/unit_risk<minimum_rr:
        return None
    q=min(plan.contracts,c.max_contracts,floor(equity*c.risk_fraction/unit_risk),floor(equity*c.margin_fraction/unit_margin))
    if q<1:return None
    p=replace(plan,contracts=q,risk_usd=q*unit_risk,net_reward_usd=q*reward)
    return Active(Position(p,fill,p.stop,p.target),signal,signal_at,b.start,c.fee(fill,q*c.contract_units),b.open,
        best_close=fill,extreme=fill)

def bracket(a,b):
    p=a.position;s=p.plan.side;stop=p.current_stop;target=p.current_target
    if s*(b.open-stop)<=0:return b.open,"gap_stop",b.start
    if s*(b.open-target)>=0:return target,"gap_target_conservative",b.start
    if a.pending_close:return b.open,a.pending_close,b.start
    hit_stop=b.low<=stop if s==1 else b.high>=stop
    hit_target=b.high>=target if s==1 else b.low<=target
    # Unknown intrabar order: assume stop first. Do not credit unseen extremes.
    if hit_stop:return stop,"ambiguous_stop_first" if hit_target else "stop",b.end
    if hit_target:return target,"target",b.end
    return None

def amend(a,d,b,c):
    p=a.position;s=p.plan.side
    if not isinstance(d,Decision):return
    if d.action=="close":a.pending_close=d.reason;return
    if d.action=="update_stop" and finite(d.stop) and s*(d.stop-p.current_stop)>=c.tick-EPS and s*(b.close-d.stop)>=c.tick-EPS and s*(p.current_target-d.stop)>=c.tick-EPS:
        a.amendments+=((b.end,"stop",p.current_stop,d.stop,d.reason),)
        a.position=replace(p,current_stop=d.stop)
    elif d.action=="update_target" and finite(d.target) and abs(d.target-p.current_target)>=c.tick-EPS and s*(d.target-b.close)>=c.tick-EPS and s*(d.target-p.current_stop)>=c.tick-EPS:
        extension=s*(d.target-p.current_target)>0
        if extension and p.extensions>=2:return
        a.amendments+=((b.end,"target",p.current_target,d.target,d.reason),)
        a.position=replace(p,current_target=d.target,extensions=p.extensions+int(extension))

def summary(trades):
    n=len(trades);wins=sum(r["net_usd"]>0 for r in trades);losses=sum(r["net_usd"]<0 for r in trades)
    pos=sum(max(0.,r["net_usd"]) for r in trades);neg=sum(max(0.,-r["net_usd"]) for r in trades)
    def average(key):
        values=[key(r) for r in trades]
        return sum(values)/n if n and None not in values else None
    directions={label:[r["net_usd"] for r in trades if r.get("side")==side]
                for label,side in (("long",1),("short",-1))}
    return dict(average_win_usd=pos/wins if wins else None,
        average_loss_usd=-neg/losses if losses else None,
        mean_holding_seconds=average(lambda r:r["closed_at"]-r["opened_at"] if "opened_at" in r else None),
        mean_giveback_usd=average(lambda r:r.get("giveback_usd")),
        sides={k:dict(trades=len(v),net_usd=sum(v) if v else None) for k,v in directions.items()},
        trades=n,wins=wins,losses=losses,breakevens=n-wins-losses,win_rate=wins/n if n else None,
        profit_factor=pos/neg if neg>EPS else None,profit_factor_status="defined" if neg>EPS else "no_losses" if n else "no_trades",
        net_usd=sum(r["net_usd"] for r in trades) if n else None,
        gross_usd=sum(r["gross_usd"] for r in trades) if n else None,
        fees_usd=sum(r["fees_usd"] for r in trades) if n else None,
        funding_usd=sum(r["funding_usd"] for r in trades) if n else None,
        modeled_adverse_execution_usd=sum(r["modeled_adverse_execution_usd"] for r in trades) if n else None,
        mean_mfe_usd=sum(r["mfe_usd"] for r in trades)/n if n else None,
        mean_mae_usd=sum(r["mae_usd"] for r in trades)/n if n else None)

def run(bars,adapter,config,*,include_trades=True,trade_start=None):
    """Adapter receives only immutable completed-bar prefix (bounded window).
    Its feature derivation is trusted code, not a sandbox. No future data passed.
    """
    config.validate();bars=tuple(bars);validate(bars)
    # Earlier bars are feature warm-up only: no signals, positions or metrics.
    if trade_start is None:trade_start=bars[0].start
    if type(trade_start) is not int or trade_start%STEP or not bars[0].start<=trade_start<bars[-1].end:
        raise ValueError("invalid_trade_start")
    warmup=(trade_start-bars[0].start)//STEP
    states={f:dict(equity=config.initial_equity,high=config.initial_equity,drawdown=0.,drawdown_pct=0.,
        active=None,pending=None,trades=[],signals=0,declined=0,fill_rejected=0,evidence_bars=0) for f in FAMILIES}
    for i,b in enumerate(bars):
        if b.start<trade_start:continue
        hist=bars[max(0,i+1-config.history_bars):i+1]
        for family,st in states.items():
            a=st["active"]
            if st["pending"] is not None:
                signal,plan,ts=st["pending"];st["pending"]=None
                a=open_position(signal,plan,b,ts,st["equity"],config)
                if a is None:st["fill_rejected"]+=1
            if a:
                hit=bracket(a,b)
                if hit is None or hit[2]!=b.start:observe(a,b.open,b.start,config)
                if hit:
                    price,reason,ts=hit;observe(a,price,ts,config)
                    r=close(a,price,ts,reason,config)
                    st["trades"].append(r);st["equity"]+=r["net_usd"];a=None
                else:
                    observe(a,b.low,b.end,config);observe(a,b.high,b.end,config);observe(a,b.close,b.end,config)
                    a.bars+=1;s=a.position.plan.side
                    if s*(b.close-a.best_close)>EPS:a.best_close=b.close;a.since_progress=0
                    else:a.since_progress+=1
                    a.extreme=max(a.extreme,b.high) if s==1 else min(a.extreme,b.low)
                    if i==len(bars)-1:
                        r=close(a,b.close,b.end,"end_of_replay",config)
                        st["trades"].append(r);st["equity"]+=r["net_usd"];a=None
                    else:
                        d=adapter.manage(family,hist,a,config)
                        amend(a,d,b,config)
            st["active"]=a
            mark=st["equity"]+(net_at(a,b.close,b.end,config) if a else 0.)
            st["high"]=max(st["high"],mark)
            dd=st["high"]-mark
            st["drawdown"]=max(st["drawdown"],dd)
            st["drawdown_pct"]=max(st["drawdown_pct"],dd/st["high"] if st["high"]>0 else 0.)
        if i==len(bars)-1:continue
        for family,st in states.items():
            if not adapter.available(family,hist):continue
            st["evidence_bars"]+=1
            if st["active"] or st["equity"]<=0:continue
            signals=tuple(adapter.signals(family,hist,config))
            plans=[]
            for signal in signals:
                if signal.family!=family:raise ValueError("foreign_signal")
                st["signals"]+=1
                version,planner=PLANNERS[family]
                p=planner(signal.setup,tick=config.tick,contract_units=config.contract_units,
                    risk_budget_usd=st["equity"]*config.risk_fraction,max_contracts=config.max_contracts,
                    costs_per_unit=config.cost_per_unit(b.close))
                if p is None:st["declined"]+=1;continue
                if (p.family,p.version)!=(family,version):raise ValueError("foreign_plan")
                plans.append((signal,p))
            if plans:
                # deterministic within family; no cross-family arbitration.
                signal,p=max(plans,key=lambda x:(x[1].net_reward_usd/x[1].risk_usd,x[1].side))
                st["pending"]=(signal,p,b.end)
    output=[]
    for f,st in states.items():
        trades=st["trades"];regimes={}
        for r in trades:regimes.setdefault(r["regime"],[]).append(r)
        output.append(dict(family=f,status="simulated" if trades else "no_trades" if st["evidence_bars"] else "insufficient_evidence",
            evidence_bars=st["evidence_bars"],candidate_attempts=st["signals"],declined=st["declined"],fill_rejected=st["fill_rejected"],
            **summary(trades),max_drawdown_usd=st["drawdown"] if st["evidence_bars"] else None,
            max_drawdown_fraction=st["drawdown_pct"] if st["evidence_bars"] else None,
            regime_results={k:summary(v) for k,v in regimes.items()},
            stop_updates=sum(x[1]=="stop" for r in trades for x in r["amendments"]),
            target_updates=sum(x[1]=="target" for r in trades for x in r["amendments"]),
            trade_history=trades if include_trades else None))
    return dict(version=VERSION,environment=config.environment,symbol=config.symbol,config=asdict(config),
        bars=len(bars)-warmup,start=trade_start,end=bars[-1].end,
        warmup_bars=warmup,
        execution_effect="none",historical_broker_verified=False,strategies=output)

