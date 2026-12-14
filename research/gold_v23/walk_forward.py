"""M26 fixed-policy rolling walk-forward research; no live authority.

Training is a reference evaluation of the unchanged policy, not optimization.
Only earlier bars are passed to each replay. No trades or capital carry across
folds. Evaluation intervals do not overlap. Data previously examined in M25
cannot be called a genuinely untouched holdout.
"""
from dataclasses import dataclass,replace,asdict
from . import historical_backtest as bt
from .backtest_features import NativeAdapter
from .contracts import finite

VERSION="gold-v23-walk-forward.1"
REGIMES=("trend","range","compression","expansion","mixed")

@dataclass(frozen=True)
class Policy:
    warmup_bars:int=720
    train_bars:int=1728
    evaluation_bars:int=864
    min_train_trades:int=30
    min_evaluation_trades:int=30
    min_regime_trades:int=10
    min_populated_folds:int=3
    stress_multiplier:float=2.
    def validate(self,config):
        counts=(self.warmup_bars,self.train_bars,self.evaluation_bars,self.min_train_trades,
                self.min_evaluation_trades,self.min_regime_trades,self.min_populated_folds)
        if any(type(v) is not int or v<=0 for v in counts) or self.warmup_bars<config.history_bars or min(self.train_bars,self.evaluation_bars)<2 or not finite(self.stress_multiplier) or self.stress_multiplier<=1:
            raise ValueError("invalid_walk_forward_policy")

@dataclass(frozen=True)
class Fold:
    number:int
    warmup_start:int
    train_start:int
    train_end:int
    evaluation_start:int
    evaluation_end:int

def folds(bars,policy):
    start=policy.warmup_bars+policy.train_bars
    out=[]
    while start+policy.evaluation_bars<=len(bars):
        train=start-policy.train_bars
        out.append(Fold(len(out)+1,bars[train-policy.warmup_bars].start,
            bars[train].start,bars[start].start,bars[start].start,
            bars[start+policy.evaluation_bars-1].end))
        start+=policy.evaluation_bars
    return tuple(out)

def slice_replay(bars,origin,start,end,policy,config,factory):
    # Bound every run by its own final bar; no future rows in adapter or replay.
    offset=(start-origin)//bt.STEP
    limit=(end-origin)//bt.STEP
    prefix=max(0,offset-policy.warmup_bars)
    report=bt.run(bars[prefix:limit],factory(),config,trade_start=start)
    if (report["start"],report["end"])!=(start,end):
        raise ValueError("window_boundary_mismatch")
    for row in report["strategies"]:
        for t in row["trade_history"]:
            if not start<t["opened_at"]<=t["closed_at"]<=end or not start<t["signal_at"]<=t["opened_at"]:
                raise ValueError("trade_outside_fold")
    return report

def expectancy(s):
    return s["net_usd"]/s["trades"] if s["trades"] else None

def compact(row):
    return {k:v for k,v in row.items() if k!="trade_history"}

def aggregate(rows,policy,*,stress=False):
    trades=[t for r in rows for t in r["trade_history"]]
    data=bt.summary(trades)
    regimes={}
    for regime in REGIMES:
        group=[t for t in trades if t["regime"]==regime]
        regimes[regime]=dict(**bt.summary(group),sample_status="sufficient_count_only" if len(group)>=policy.min_regime_trades else "insufficient_sample")
    populated=sum(r["trades"]>0 for r in rows)
    evidence=sum(r["evidence_bars"] for r in rows)
    dd=[r["max_drawdown_usd"] for r in rows if r["max_drawdown_usd"] is not None]
    dd_pct=[r["max_drawdown_fraction"] for r in rows if r["max_drawdown_fraction"] is not None]
    sample=("insufficient_evidence" if not evidence else "no_trades" if not trades else
            "insufficient_sample" if len(trades)<policy.min_evaluation_trades or populated<policy.min_populated_folds else "sufficient_count_only")
    return dict(**data,status=sample,evidence_bars=evidence,
        populated_folds=populated,positive_folds=sum(r["net_usd"] is not None and r["net_usd"]>0 for r in rows),
        negative_folds=sum(r["net_usd"] is not None and r["net_usd"]<0 for r in rows),
        flat_trade_folds=sum(r["net_usd"]==0 for r in rows if r["trades"]),
        no_trade_folds=sum(not r["trades"] and r["evidence_bars"]>0 for r in rows),
        missing_evidence_folds=sum(not r["evidence_bars"] for r in rows),
        worst_fold_drawdown_usd=max(dd) if dd else None,worst_fold_drawdown_fraction=max(dd_pct) if dd_pct else None,
        expectancy_usd=expectancy(data),regime_results=regimes)

def compare(train,test,stress,policy):
    a,b,c=map(expectancy,(train,test,stress))
    flags=[]
    if train["trades"]<policy.min_train_trades:flags.append("training_sample_small")
    if test["trades"]<policy.min_evaluation_trades:flags.append("evaluation_sample_small")
    if not test["evidence_bars"]:flags.append("evaluation_evidence_missing")
    elif not test["trades"]:flags.append("evaluation_no_trades")
    if a is not None and b is not None:
        if a>0 and b<=0:flags.append("positive_train_to_nonpositive_evaluation")
        if a>0 and b<a*.5:flags.append("evaluation_expectancy_below_half_training")
    if b is not None and c is not None and b>0 and c<=0:flags.append("positive_evaluation_fails_cost_stress")
    if test["trades"] and not stress["trades"]:flags.append("no_stress_trades")
    return dict(training_expectancy_usd=a,evaluation_expectancy_usd=b,stress_expectancy_usd=c,
        expectancy_delta_usd=b-a if a is not None and b is not None else None,
        diagnostics=flags,overfitting_proven=False)

def run(bars,config,policy=Policy(),*,adapter_factory=NativeAdapter,previously_examined=True):
    config.validate();policy.validate(config);bars=tuple(bars);bt.validate(bars)
    if type(previously_examined) is not bool:raise ValueError("invalid_provenance")
    windows=folds(bars,policy)
    if not windows:
        return dict(version=VERSION,status="insufficient_history",folds=[],strategies=[],
            input_bars=len(bars),required_bars=policy.warmup_bars+policy.train_bars+policy.evaluation_bars,
            environment=config.environment,symbol=config.symbol,execution_effect="none")
    mult=policy.stress_multiplier
    stressed=replace(config,commission_bps=config.commission_bps*mult,
        half_spread_bps=config.half_spread_bps*mult,slippage_bps=config.slippage_bps*mult,
        funding_bps_per_8h=config.funding_bps_per_8h*mult)
    stressed.validate()
    origin=bars[0].start;results=[]
    per={f:dict(train=[],evaluation=[],stress=[]) for f in bt.FAMILIES}
    for w in windows:
        train=slice_replay(bars,origin,w.train_start,w.train_end,policy,config,adapter_factory)
        test=slice_replay(bars,origin,w.evaluation_start,w.evaluation_end,policy,config,adapter_factory)
        cost=slice_replay(bars,origin,w.evaluation_start,w.evaluation_end,policy,stressed,adapter_factory)
        rows=[]
        for x,y,z in zip(train["strategies"],test["strategies"],cost["strategies"]):
            f=x["family"]
            if not f==y["family"]==z["family"]:raise ValueError("family_mismatch")
            for key,r in (("train",x),("evaluation",y),("stress",z)):per[f][key].append(r)
            rows.append(dict(family=f,train=compact(x),evaluation=compact(y),stress=compact(z),
                comparison=compare(x,y,z,policy)))
        results.append(dict(window=asdict(w),strategies=rows))
    summaries=[]
    for family,group in per.items():
        ev=aggregate(group["evaluation"],policy)
        stress=aggregate(group["stress"],policy)
        comparisons=[r["comparison"] for fold in results for r in fold["strategies"] if r["family"]==family]
        flags=sorted({v for r in comparisons for v in r["diagnostics"]})
        if ev["status"]!="sufficient_count_only":flags.append("overall_evaluation_sample_insufficient")
        if ev["positive_folds"] and ev["negative_folds"]:flags.append("mixed_fold_profit_signs")
        if ev["net_usd"] is not None and stress["net_usd"] is not None and ev["net_usd"]>0>=stress["net_usd"]:flags.append("aggregate_positive_fails_cost_stress")
        # Overlapping training windows are deliberately not pooled as trades.
        summaries.append(dict(family=family,evaluation=ev,stress=stress,
            training_trades_per_fold=[r["trades"] for r in group["train"]],
            diagnostics=sorted(set(flags)),robustness_established=False))
    return dict(version=VERSION,status="evaluated",environment=config.environment,symbol=config.symbol,
        input_bars=len(bars),input_start=origin,input_end=bars[-1].end,policy=asdict(policy),
        config=asdict(config),stress_config=asdict(stressed),fold_count=len(windows),
        unused_tail_bars=(bars[-1].end-windows[-1].evaluation_end)//bt.STEP,
        evaluation_bars=len(windows)*policy.evaluation_bars,folds=results,strategies=summaries,
        training_method="fixed_policy_reference_no_fitting",capital_model="reset_each_window",
        previously_examined=previously_examined,untouched_holdout_established=False,
        historical_broker_verified=False,execution_effect="none")
