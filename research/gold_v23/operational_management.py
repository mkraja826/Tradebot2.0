"""Native management inputs from current quotes and completed observed bars.

Uses the execution journal's original setup and persistent owner. No submission,
position adoption, policy change or synthetic mark/tape/settlement data.
"""
from contextlib import closing
from dataclasses import replace
from .backtest_features import NativeAdapter,vwap_at
from .historical_backtest import valid_bar
from .execution_contract import equal,Snapshot,warning
from .contracts import MarketUpdate,finite
from . import swing_continuation as sw,structure_breakout as sb,volatility_expansion as ve
from . import vwap_mean_reversion as vw,opening_range_breakout as orb,profit_retention as pr


def sample(journal,snapshot,bars,config,*,now,adapter=None,exit_fee_rate=None,funding_paid=None):
    """Persist only monotonic samples for the already reconciled owner.

    Missing financial costs suppress retention estimates only; they never stop
    native SL/TP management. Historical gaps produce warnings, not fake bars.
    """
    if not isinstance(snapshot,Snapshot) or not snapshot.valid(journal.scope,now):
        return dict(update=None,retention=None,warnings=[warning("management_quote_unavailable")])
    bars=tuple(bars)
    if (len(bars)<2 or bars[-1].end!=now//300*300 or any(not valid_bar(b) for b in bars)
        or any(a.start>=b.start for a,b in zip(bars,bars[1:]))):
        return dict(update=None,retention=None,warnings=[warning("management_bars_retry_required")])
    adapter=adapter or NativeAdapter();x=adapter.context(bars)
    if x is None:return dict(update=None,retention=None,warnings=[warning("management_features_unavailable")])
    warnings=[];retention=None
    if any(a.end!=b.start for a,b in zip(bars,bars[1:])):
        warnings.append(warning("management_observation_gap"))
    with closing(journal.connect()) as db,db:
        db.execute("BEGIN IMMEDIATE");state=journal.state(db);o=state["owner"]
        if (not o or not o["entry_terminal"] or snapshot.entry_id!=o["entry_id"]
            or abs(snapshot.signed_size)!=o["owned_qty"] or state["last_at"]!=snapshot.at
            or not equal(snapshot.fill,o["fill"]) or snapshot.signed_size*o["plan"].side<=0):
            return dict(update=None,retention=None,warnings=[warning("management_owner_unconfirmed")])
        setup=o.get("native_setup")
        if setup is None:return dict(update=None,retention=None,warnings=[warning("original_setup_unavailable")])
        p=o["plan"];s=p.side;opened=o["opened_at"]
        m=o.setdefault("management_samples",dict(last_bar=None,bars=0,best_close=o["fill"],extreme=o["fill"],since_progress=0))
        for b in bars:
            # An entry halfway through an interval does not own the earlier high/low.
            if b.start<opened or m["last_bar"] is not None and b.end<=m["last_bar"]:continue
            if m["last_bar"] is not None and b.start!=m["last_bar"]:
                warnings.append(warning("management_observation_gap"))
            favorable=b.high if s==1 else b.low
            progress=s*(favorable-m["extreme"])>0
            if progress:m["extreme"]=favorable
            if s*(b.close-m["best_close"])>0:m["best_close"]=b.close
            m.update(last_bar=b.end,bars=m["bars"]+1,since_progress=0 if progress else m["since_progress"]+1)
        # Retention requires known current quantity, observed fees and explicit
        # settlement evidence. Never silently assume funding is zero.
        if exit_fee_rate is not None and funding_paid is not None:
            if finite(exit_fee_rate,funding_paid) and exit_fee_rate>=0 and o["entry_fee"] is not None:
                ep=o.get("retention_episode")
                if ep is None or ep.plan.contracts!=o["owned_qty"]:
                    pp=replace(p,contracts=o["owned_qty"],risk_usd=p.risk_usd*o["owned_qty"]/p.contracts,
                        net_reward_usd=p.net_reward_usd*o["owned_qty"]/p.contracts)
                    ep=pr.open_episode(o["entry_id"],pp,fill=o["fill"],contract_units=o["contract_units"],
                        opened_at=opened,entry_fee_usd=o["entry_fee"]*o["owned_qty"]/o["filled"],
                        environment=journal.scope.environment,symbol=journal.scope.symbol)
                    if o["owned_qty"]!=o["filled"]:warnings.append(warning("retention_resampled_after_partial_exit"))
                if snapshot.at>ep.last_at:
                    price=snapshot.bid if s==1 else snapshot.ask
                    ep=pr.observe(ep,pr.Quote(snapshot.at,snapshot.bid,snapshot.ask,price*ep.units*exit_fee_rate,funding_paid))
                o["retention_episode"]=ep;retention=ep
        else:warnings.append(warning("retention_cost_evidence_unavailable"))
        journal.save(db,state)
        progress=dict(m)
    b=bars[-1];prev=bars[-2];mark=snapshot.mark;spread=snapshot.ask-snapshot.bid;a=x.atr
    n=progress["bars"];best=progress["best_close"];extreme=progress["extreme"];since=progress["since_progress"]
    active=[z for z in bars if z.start>=opened]
    def streak(pred):
        count=0
        for z in reversed(active):
            if not pred(z):break
            count+=1
        return count
    swing=min(z.low for z in bars[-3:]) if s==1 else max(z.high for z in bars[-3:])
    target=max(z.high for z in bars[-73:-1]) if s==1 else min(z.low for z in bars[-73:-1])
    cost=p.costs_per_unit
    # Keep the plan's slippage allowance. Replace planned trading charges only
    # when actual entry commission and a current exit fee estimate are available.
    if (o["filled"]==o["owned_qty"] and o.get("entry_fee") is not None
        and finite(exit_fee_rate,funding_paid) and exit_fee_rate>=0):
        units=o["filled"]*o["contract_units"]
        observed=(o["entry_fee"]+funding_paid)/units+mark*exit_fee_rate
        cost=max(cost,observed+mark*2*config.slippage_bps/10000)
    update=None
    if p.family=="mark_trend_pullback":
        update=MarketUpdate(mark,b.close,a,n,best,swing,target,
            trend_aligned=x.hourly50 is not None and x.mid_direction==s and s*(x.hourly20-x.hourly50)>0,
            structure_invalidated=s*(b.close-setup.pullback_extreme)<0,momentum_confirmed=s*x.macd>0,costs_per_unit=cost)
    elif p.family==sw.FAMILY:
        update=sw.SwingUpdate(mark,b.close,a,n,best,extreme,x.ema9,x.ema21,x.prior_macd,x.macd,since,
            invalidated=s*(b.close-setup.retracement)<0,new_impulse=s*(b.close-prev.close)>.2*a,
            next_target=target,costs_per_unit=cost)
    elif p.family==sb.FAMILY:
        level=p.range_high if s==1 else p.range_low;recent=bars[-4:-1]
        lo=min(z.low for z in recent);hi=max(z.high for z in recent)
        update=sb.BreakoutUpdate(mark,b.close,a,n,best,sum(s*(z.close-level)>0 for z in active),
            streak(lambda z:s*(z.close-level)<=0),rejection_confirmed=s*(b.close-prev.close)<0,
            consolidation_low=lo,consolidation_high=hi,consolidation_break_confirmed=s*(b.close-(hi if s==1 else lo))>.1*a,
            costs_per_unit=cost)
    elif p.family==ve.FAMILY and x.width and x.prior_width:
        update=ve.ExpansionUpdate(mark,b.close,a,x.width,x.prior_width,b.close-prev.close,spread,n,best,extreme,
            min(n,x.contraction_streak),since,fresh_expansion=x.width>=1.15*x.prior_width,next_barrier=target,costs_per_unit=cost)
    elif p.family==vw.FAMILY and x.vwap and x.prior_vwap:
        update=vw.ReversionUpdate(mark,b.close,x.vwap,x.prior_vwap,a,x.adx5,x.prior_rsi,x.rsi,spread,n,
            best,since,streak(lambda z:s*(z.close-z.open)<0),swing,cost)
    elif p.family==orb.FAMILY:
        v=vwap_at(bars,p.window.start,b.end)
        if v:
            level=p.range_high if s==1 else p.range_low
            update=orb.OrbUpdate(now,b.end,mark,b.close,a,v.value,b.close-prev.close,spread,n,best,
                streak(lambda z:s*(z.close-level)<=0),since,swing,new_breakout_confirmed=s*(b.close-prev.close)>.2*a,
                next_barrier=target,costs_per_unit=cost)
    if update is None:warnings.append(warning("native_management_tape_unavailable"))
    return dict(update=update,retention=retention,warnings=warnings)
