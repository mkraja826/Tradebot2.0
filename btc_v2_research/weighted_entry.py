"""Experimental directional scores, not calibrated probabilities."""
import math

WEIGHTS={"structure":25,"flow":20,"depth":15,"open_interest":15,"liquidations":10,"macro":10,"positioning":5}

def score(features, threshold=65, min_coverage=70, min_margin=15):
    if not all(math.isfinite(x) and 0<=x<=100 for x in (threshold,min_coverage,min_margin)):
        raise ValueError("invalid scoring thresholds")
    details={}
    bullish=bearish=coverage=0.
    for name,weight in WEIGHTS.items():
        value=features.get(name)
        if value is None:
            details[name]={"status":"unavailable","weight":weight}
            continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not -1<=value<=1:
            raise ValueError("invalid directional feature: "+name)
        coverage+=weight
        long_points=weight*max(0,value)
        short_points=weight*max(0,-value)
        bullish+=long_points
        bearish+=short_points
        details[name]={"status":"available","weight":weight,"long_points":long_points,"short_points":short_points}
    side=0
    if coverage>=min_coverage and max(bullish,bearish)>=threshold and abs(bullish-bearish)>=min_margin and bullish!=bearish:
        side=1 if bullish>bearish else -1
    return dict(side=side,bullish=bullish,bearish=bearish,coverage=coverage,details=details,execution_eligible=False,reason="candidate" if side else "insufficient_coverage_or_directional_evidence")
