"""Offline hypothesis only; never certify historical publication or execution."""
from btc_v2_research.flow_alignment import align
import math

def evaluate(context,asof,flow,oi,funding,book):
    side=context.get("candidates",{}).get("breakout_retest",0)
    if side not in (-1,1):
        return {"side":0,"reason":"no_breakout","execution_eligible":False}
    features=align(asof,flow,oi,funding,book)
    # Historical 30-second snapshots plus modeled publication delay.
    # Live freshness requirements remain unchanged.
    features['book']=book.at(asof,35)
    checks={}
    for name,key in (("flow","delta_ratio"),("oi","change_pct"),("book","imbalance"),("funding","funding_rate")):
        row=features[name]
        value=row.get(key) if row else None
        if not isinstance(value,(int,float)) or not math.isfinite(value):
            return {"side":0,"reason":name+"_unavailable","execution_eligible":False}
    checks["flow"]=side*features["flow"]["delta_ratio"]>=.10
    checks["oi"]=features["oi"]["change_pct"]>0
    checks["depth"]=side*features["book"]["imbalance"]>=.05
    checks["funding_not_crowded"]=side*features["funding"]["funding_rate"]<=.0005
    return {"side":side if all(checks.values()) else 0,"checks":checks,"features":features,"availability":"modeled_unverified","historical_depth_max_age_seconds":35,"execution_eligible":False}
