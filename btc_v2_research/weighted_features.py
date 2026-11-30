"""Historical feature mapping; availability is modeled, not live verified."""
from btc_v2_research.weighted_entry import score
from btc_v2_research.context_scoring import macro_score,liquidation_score

def clip(x):
    return max(-1.,min(1.,x))

def evaluate(context,asof,flow,oi,funding,book,*,macro=None,liquidations=None):
    features={}
    if context.get("status")=="observed" and context.get("asof")==asof:
        trend=context["hour_trend"]
        checks=context["checks"]
        fast,slow=checks["ema9_15m"],checks["ema21_15m"]
        features["structure"]=(trend+(1 if fast>slow else -1 if fast<slow else 0))/2
    f=flow.at(asof,30)
    d=book.at(asof,35)
    o=oi.at(asof,300)
    p=funding.at(asof,28800)
    if f is not None:
        features["flow"]=clip(f["delta_ratio"]/.3)
    if d is not None:
        features["depth"]=clip(d["imbalance"]/.2)
    # OI alone has no directional sign. Use aggressive flow as a proxy
    # only for expanding positions, not as proof of long/short positioning.
    if o is not None and o.get("change_pct") is not None and f is not None:
        features["open_interest"]=features["flow"]*clip(max(0,o["change_pct"])/.5)
    if p is not None:
        features["positioning"]=clip(-p["funding_rate"]/.001)
    features['macro']=macro_score(macro,asof)
    features['liquidations']=liquidation_score(liquidations,asof)
    result=score(features)
    return dict(result,asof=asof,features=features,availability="modeled_unverified",execution_eligible=False)
