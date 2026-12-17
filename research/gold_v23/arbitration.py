"""Deterministic offline ranking of independent Gold V2.3 strategy proposals.

Scores are bounded research heuristics, not success probabilities or calibrated
expectancy. Only planners create SL/TP; arbitration does not modify their plans.
No broker, database, service or order submission dependencies.
"""
from dataclasses import dataclass
from . import (trend_pullback as tp, swing_continuation as sw,
               structure_breakout as sb, volatility_expansion as ve,
               vwap_mean_reversion as vw, opening_range_breakout as orb)
from .contracts import EntryPlan, finite
from .market_features import Features, Economics, Regime, classify
from .macro_intelligence import MacroContext, Adjustment, evaluate, adjustment

VERSION="gold-v23-arbitration.1"
# Canonical order is part of the versioned deterministic tie-break.
REGISTRY=((tp.FAMILY,tp.VERSION,tp.PullbackSetup,tp.plan),
          (sw.FAMILY,sw.VERSION,sw.SwingSetup,sw.plan),
          (sb.FAMILY,sb.VERSION,sb.BreakoutSetup,sb.plan),
          (ve.FAMILY,ve.VERSION,ve.ExpansionSetup,ve.plan),
          (vw.FAMILY,vw.VERSION,vw.ReversionSetup,vw.plan),
          (orb.FAMILY,orb.VERSION,orb.OrbSetup,orb.plan))
FAMILIES=tuple(row[0] for row in REGISTRY)
_LOOKUP={row[0]:row[1:] for row in REGISTRY}
_ORDER={family:i for i,family in enumerate(FAMILIES)}
# Research suitability priors in registry order: not measured success rates.
FIT={"trend":(90,90,65,60,25,55),
     "range":(35,30,55,35,95,45),
     "compression":(35,35,70,60,60,60),
     "expansion":(60,85,90,95,20,75),
     "mixed":(55,55,55,55,55,55)}

@dataclass(frozen=True)
class Candidate:
    family: str
    boundary: int
    setup: object

@dataclass(frozen=True)
class Ranked:
    family: str
    side: int
    mode: str
    plan: EntryPlan
    score: int
    regime_fit: int
    net_reward_risk: float
    fee_efficiency: float
    base_score: int|None=None
    macro_adjustment: Adjustment|None=None

@dataclass(frozen=True)
class Diagnostic:
    family: str
    side: int
    reason: str

@dataclass(frozen=True)
class Result:
    status: str
    regime: Regime|None
    selected: Ranked|None
    ranked: tuple[Ranked,...]
    diagnostics: tuple[Diagnostic,...]
    version: str=VERSION
    execution_effect: str="none"
    macro_context: MacroContext|None=None

def same(a,b):
    return finite(a,b) and abs(a-b)<=max(1e-8,abs(b)*1e-10)

def pairs_equal(*pairs):
    return all(same(a,b) for a,b in pairs)

def consistent(c: Candidate,f: Features)->bool:
    """Bind common evidence to one closed snapshot. Other setup-specific fields
    remain the responsibility of the adapter; this is not provenance verification.
    """
    x=c.setup
    if (type(c.boundary) is not int or c.boundary!=f.boundary
        or type(x.side) is not int or x.side not in (-1,1)
        or not pairs_equal((x.entry,f.entry(x.side)),(x.atr,f.atr))):
        return False
    if c.family==tp.FAMILY:
        return (x.mid_direction==f.mid_direction and pairs_equal(
            (x.hourly_ema20,f.hourly_ema20),(x.hourly_ema50,f.hourly_ema50),
            (x.adx15,f.adx15),(x.ema9,f.ema9),(x.ema21,f.ema21),
            (x.prior_close,f.prior_close),(x.last_close,f.close)))
    if c.family==sw.FAMILY:
        return pairs_equal((x.ema9,f.ema9),(x.ema21,f.ema21),(x.adx,f.adx5),
                           (x.macd,f.macd),(x.prior_macd,f.prior_macd),
                           (x.prior_close,f.prior_close),(x.close,f.close))
    if c.family==sb.FAMILY:
        bar=x.retest if x.mode=="retest" else x.breakout
        return (isinstance(bar,sb.Bar) and bar.boundary==f.boundary
                and pairs_equal((bar.close,f.close),(x.prior_atr,f.prior_atr))
                and (x.mode=="retest" or same(x.prior_close,f.prior_close)))
    if c.family==ve.FAMILY:
        return pairs_equal((x.prior_atr,f.prior_atr),(x.prior_band_width,f.prior_bandwidth),
                           (x.band_width,f.bandwidth),(x.compression_percentile,f.compression_percentile),
                           (x.prior_close,f.prior_close),(x.close,f.close),(x.spread,f.spread))
    if c.family==vw.FAMILY:
        return (isinstance(x.vwap,vw.Vwap) and isinstance(x.prior_vwap,vw.Vwap)
                and x.vwap.boundary==f.boundary and x.prior_vwap.boundary==f.boundary-300
                and pairs_equal((x.vwap.value,f.vwap),(x.prior_vwap.value,f.prior_vwap),
                                (x.adx,f.adx5),(x.prior_atr,f.prior_atr),
                                (x.prior_close,f.prior_close),(x.close,f.close),(x.spread,f.spread)))
    if c.family==orb.FAMILY:
        return (isinstance(x.range,orb.OpeningRange) and x.range.window in f.sessions
                and isinstance(x.acceptance,orb.Bar) and isinstance(x.breakout,orb.Bar)
                and x.as_of==f.as_of and x.acceptance.end==f.boundary
                and pairs_equal((x.acceptance.close,f.close),(x.breakout.close,f.prior_close),
                                (x.vwap,dict(f.session_vwaps).get(x.range.window,f.vwap)),(x.spread,f.spread)))
    return False

def economics(p,e,f,family,version,side):
    """Independently recompute fees and risk, never trust a caller-supplied score."""
    if (not isinstance(p,EntryPlan) or p.family!=family or p.version!=version
        or type(p.side) is not int or p.side!=side or type(p.contracts) is not int
        or not 1<=p.contracts<=e.max_contracts
        or not finite(p.entry,p.stop,p.target,p.atr,p.risk_usd,p.net_reward_usd,p.costs_per_unit)
        or min(p.entry,p.stop,p.target,p.atr)<=0
        or not pairs_equal((p.entry,f.entry(side)),(p.atr,f.atr),(p.costs_per_unit,e.costs))):
        return None
    gross=side*(p.target-p.entry)
    loss=side*(p.entry-p.stop)
    if loss<=0 or gross<=e.costs:
        return None
    risk=(loss+e.costs)*p.contracts*e.contract_units
    reward=(gross-e.costs)*p.contracts*e.contract_units
    if (not finite(risk,reward) or risk<=0 or reward<=0
        or risk>e.risk_budget_usd+1e-8 or not pairs_equal((p.risk_usd,risk),(p.net_reward_usd,reward))):
        return None
    rr=reward/risk
    eff=(gross-e.costs)/gross
    return (rr,eff) if finite(rr,eff) else None

def score(family,side,regime,rr,eff):
    fit=FIT[regime.primary][_ORDER[family]]
    if family==orb.FAMILY and regime.active_openings:
        fit=max(fit,90)
    if regime.trend_side and side!=regime.trend_side and family!=vw.FAMILY:
        fit=max(0,fit-20)
    if regime.thin_liquidity:
        fit=max(0,fit-25)
    # Integer points: net R:R 45%, retained gross reward 25%, suitability 30%.
    # Cap R:R at 3 rather than rewarding implausibly distant targets without bound.
    points=round(45*min(rr/3,1)+25*eff+30*fit/100,6)
    return round(points*100),fit

def arbitrate(f: Features,e: Economics,candidates,*,modes=None,macro=None)->Result:
    """Call each matching independent planner; rank only its eligible proposals.
    Enabled and shadow are separate: shadow ranks are visible but never selected.
    One candidate per family/side per boundary; conflicting duplicates are isolated.
    """
    if not isinstance(f,Features) or not f.valid():
        return Result("invalid_features",None,None,(),())
    if not isinstance(e,Economics) or not e.valid():
        return Result("invalid_economics",None,None,(),())
    regime=classify(f)
    # Optional macro context must never disable otherwise eligible candidates.
    try:
        context=evaluate(macro,as_of=f.as_of) if macro is not None else None
    except (ValueError,TypeError,ArithmeticError,AttributeError):
        context=evaluate(None,as_of=f.as_of)
    modes={} if modes is None else modes
    if (not isinstance(modes,dict) or any(k not in _LOOKUP or v not in ("enabled","shadow","disabled")
                                         for k,v in modes.items())):
        return Result("invalid_modes",regime,None,(),())
    grouped={}
    diag=[]
    for c in candidates:
        if not isinstance(c,Candidate) or not isinstance(c.family,str) or c.family not in _LOOKUP:
            diag.append(Diagnostic("unknown",0,"unknown_candidate"))
            continue
        version,cls,planner=_LOOKUP[c.family]
        if not isinstance(c.setup,cls) or type(c.setup.side) is not int or c.setup.side not in (-1,1):
            diag.append(Diagnostic(c.family,0,"wrong_setup_type_or_side"))
            continue
        grouped.setdefault((c.family,c.setup.side),[]).append(c)
    ranked=[]
    for (family,side),group in sorted(grouped.items(),key=lambda kv:(_ORDER[kv[0][0]],kv[0][1])):
        mode=modes.get(family,"enabled")
        if mode=="disabled":
            diag.append(Diagnostic(family,side,"disabled"))
            continue
        if len(group)!=1:
            diag.append(Diagnostic(family,side,"duplicate_candidate"))
            continue
        c=group[0]
        version,cls,planner=_LOOKUP[family]
        try:
            if not consistent(c,f):
                diag.append(Diagnostic(family,side,"snapshot_mismatch_or_missing_feature"))
                continue
            p=planner(c.setup,**e.kwargs())
            if p is None:
                diag.append(Diagnostic(family,side,"strategy_declined"))
                continue
            metrics=economics(p,e,f,family,version,side)
            if metrics is None:
                diag.append(Diagnostic(family,side,"plan_economics_mismatch"))
                continue
            rr,eff=metrics
            points,fit=score(family,side,regime,rr,eff)
            if context is None:
                ranked.append(Ranked(family,side,mode,p,points,fit,rr,eff))
            else:
                adj=adjustment(context,family,side)
                adjusted=max(0,min(10000,points+adj.score_delta))
                ranked.append(Ranked(family,side,mode,p,adjusted,fit,rr,eff,points,adj))
        except (ValueError,TypeError,ArithmeticError,AttributeError):
            diag.append(Diagnostic(family,side,"candidate_evaluation_error"))
    from .macro_intelligence import MacroSnapshot
    daily=macro.daily_bias if isinstance(macro,MacroSnapshot) and macro.as_of==f.as_of else None
    if type(daily) is not int or daily not in (-1,1):daily=0
    ranked.sort(key=lambda r:(-r.score,-r.net_reward_risk,-r.fee_efficiency,-daily*r.side,_ORDER[r.family],r.side))
    diag.sort(key=lambda d:(d.family,d.side,d.reason))
    winner=next((r for r in ranked if r.mode=="enabled"),None)
    return Result("selected" if winner else "no_enabled_opportunity",regime,winner,tuple(ranked),tuple(diag),macro_context=context)

def margins(candidate):
    """Selected native thresholds. Signed distance in the named units, not a win probability."""
    x=candidate.setup;s=x.side;a=x.atr
    if candidate.family==tp.FAMILY:
        return dict(adx=x.adx15-tp.Policy().min_adx,hourly_alignment=s*(x.hourly_ema20-x.hourly_ema50),
                    reclaim=s*(x.last_close-x.ema9),pullback=s*(x.prior_ema9-x.prior_close))
    if candidate.family==sw.FAMILY:
        return dict(adx=x.adx-22,impulse=s*(x.impulse-x.old_impulse),
                    breakout=s*(x.close-x.impulse)-.1*a,momentum=s*(x.macd-x.prior_macd))
    if candidate.family==sb.FAMILY:
        return dict(atr=x.atr-1.1*x.prior_atr,range_width=x.range_high-x.range_low-1.5*a,
                    breakout=s*(x.breakout.close-(x.range_high if s==1 else x.range_low))-.15*a)
    if candidate.family==ve.FAMILY:
        return dict(atr=a-1.2*x.prior_atr,compression=25-x.compression_percentile,
                    expansion=x.band_width-1.25*x.prior_band_width,spread=.2*a-x.spread)
    if candidate.family==vw.FAMILY:
        return dict(adx=22-x.adx,spread=.2*a-x.spread,stability=.15*a-abs(x.vwap.value-x.prior_vwap.value),
                    reclaim=s*(x.close-x.vwap.value)+1.5*x.vwap.sigma)
    edge=x.range.high if s==1 else x.range.low
    return dict(acceptance=s*(x.acceptance.close-edge)-.15*a,spread=.2*a-x.spread,
                vwap_alignment=s*(x.entry-x.vwap),momentum=s*x.momentum)


def explain(event,recovery,candidates):
    """Reuse the actual ranked result. Diagnostics have no execution authority."""
    ar=recovery.baseline.arbitration if recovery.baseline else None
    if ar is None:return
    ranked={(r.family,r.side):r for r in ar.ranked}
    rejected={(d.family,d.side):d.reason for d in ar.diagnostics}
    for row in event.get("family_evaluations",()):
        details=[]
        for c in candidates:
            if c.family!=row["family"]:continue
            side=c.setup.side;key=(c.family,side);r=ranked.get(key)
            reason=rejected.get(key)
            if c.family+":"+str(side) in recovery.rejected:reason="failed_setup_repeat"
            values=margins(c)
            strict={"hourly_alignment","momentum","vwap_alignment","impulse"}
            if c.family==tp.FAMILY:strict.add("reclaim")
            failed=[k for k,v in values.items() if v<0 or (k in strict and v==0)]
            details.append(dict(side=side,reason=reason,score=r.score if r else None,
                net_reward_risk=r.net_reward_risk if r else None,
                margins=values,failed=failed,passed=[k for k in values if k not in failed]))
        row["directions"]=details
    a=recovery.allocation
    if a:
        event["selection"]=dict(family=a.plan.family,side=a.plan.side,score=a.score,
            contracts=a.plan.contracts,stop=a.plan.stop,target=a.plan.target,
            planned_loss_usd=a.plan.risk_usd,net_reward_usd=a.plan.net_reward_usd,
            notional_usd=a.notional_usd,estimated_margin_usd=a.estimated_margin_usd,
            limiting_caps=a.limiting_caps)
