"""Compare frozen candidates on identical independent public inputs."""
import argparse
import hashlib
import json
from pathlib import Path
from btc_v2_research.intraday_history import validate,RESOLUTIONS
from btc_v2_research.intraday_replay import simulate,CANDIDATES,EXPERIMENTS

def study(paths,start,end,with_flow=False,compare_exits=False,with_weighted=False):
    inputs={}
    hashes={}
    for resolution,path in zip(("5m","15m","1h"),paths):
        raw=Path(path).read_bytes()
        doc=json.loads(raw)
        if doc["resolution"]!=resolution or doc["source"]!="Delta India public candles":
            raise ValueError("wrong input provenance or resolution")
        step=RESOLUTIONS[resolution]
        inputs[resolution]={k:validate(doc["data"][k],doc["start"],doc["end_exclusive"],step) for k in ("trade","mark")}
        hashes[resolution]=hashlib.sha256(raw).hexdigest()
    if start%300 or end%300 or start>=end:
        raise ValueError("invalid evaluation window")
    for resolution,data in inputs.items():
        if data["trade"][0]["time"]>start-60*3600 or data["trade"][-1]["time"]+RESOLUTIONS[resolution]<end:
            raise ValueError("insufficient warmup or coverage")
    a,b,c=(inputs[k]["trade"] for k in ("5m","15m","1h"))
    results={}
    feature_evaluator=None
    coverage=None
    exit_flow=None
    candidates=CANDIDATES+EXPERIMENTS
    if with_flow or with_weighted:
        from datetime import datetime,timezone
        from btc_v2_research.flow_dataset import assemble,evaluator
        if start%86400 or end%86400:
            raise ValueError('flow study requires UTC day boundaries')
        indexes,coverage=assemble(*(datetime.fromtimestamp(t,timezone.utc).date().isoformat() for t in (start,end)))
        feature_evaluator=evaluator(indexes)
        def exit_flow(asof):
            row=indexes[0].at(asof,30)
            return row['delta_ratio'] if row is not None else None
        candidates=('breakout_retest','flow_breakout') if with_flow else ('breakout_retest',)
        if with_weighted:
            from btc_v2_research.weighted_features import evaluate as weighted_evaluate
            from btc_v2_research.regime_selector import select
            def weighted_callback(context,asof):
                return select(context,weighted_evaluate(context,asof,*indexes))
            candidates+=('weighted_regime',)
    for candidate in candidates:
        callback=weighted_callback if candidate=='weighted_regime' else feature_evaluator
        metrics,trades=simulate(a,b,c,inputs["5m"]["mark"],candidate,start,end,feature_evaluator=callback)
        results[candidate]={"metrics":metrics,"trades":trades}
        if compare_exits:
            metrics,trades=simulate(a,b,c,inputs["5m"]["mark"],candidate,start,end,feature_evaluator=callback,adaptive_exits=True,exit_flow=exit_flow)
            results[candidate+"_adaptive"]={"metrics":metrics,"trades":trades}
    return {"mode":"research_only","start":start,"end_exclusive":end,"input_sha256":hashes,"feature_coverage":coverage,"feature_availability":"modeled_unverified" if with_flow or with_weighted else None,"results":results}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("five")
    p.add_argument("fifteen")
    p.add_argument("hour")
    p.add_argument("start",type=int)
    p.add_argument("end",type=int)
    p.add_argument('--with-flow',action='store_true')
    p.add_argument('--compare-exits',action='store_true')
    p.add_argument('--with-weighted',action='store_true')
    a=p.parse_args()
    print(json.dumps(study((a.five,a.fifteen,a.hour),a.start,a.end,a.with_flow,a.compare_exits,a.with_weighted),allow_nan=False,indent=2))
