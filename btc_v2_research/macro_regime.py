"""Experimental descriptive macro context; not an execution signal."""
import math
from datetime import date

FEATURES = ("broad_usd", "real_yield_10y", "fed_assets")

def classify(current, previous):
    changes = {}
    for name in FEATURES:
        a, b = current.get(name), previous.get(name)
        if not a or not b or a.get("series") != b.get("series"):
            continue
        try:
            x, y = float(a["value"]), float(b["value"])
            days = (date.fromisoformat(a["observation_date"]) -
                    date.fromisoformat(b["observation_date"])).days
            if not all(map(math.isfinite,(x,y))) or not 5 <= days <= 14:
                continue
            if name == "real_yield_10y":
                changes[name] = (x-y)*100
            elif y > 0 and x > 0:
                changes[name] = (x/y-1)*100
        except (KeyError, TypeError, ValueError):
            continue
    result = dict(changes=changes, coverage=len(changes)/len(FEATURES),
                  regime="unknown", execution_eligible=False,
                  calibrated=False, historical_backtest_eligible=False)
    if len(changes) != len(FEATURES):
        return result
    usd, yields, assets = (changes[n] for n in FEATURES)
    if usd < 0 and yields < 0 and assets > 0:
        result["regime"] = "easing_context"
    elif usd > 0 and yields > 0 and assets < 0:
        result["regime"] = "tightening_context"
    else:
        result["regime"] = "mixed_context"
    return result
