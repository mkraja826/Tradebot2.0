"""Experimental context scores; never infer missing historical observations."""
import math

def _valid(row,asof,max_age):
    if not row or row.get("coverage_verified") is not True:
        return False
    event,available=row.get("event_time"),row.get("available_at")
    return all(isinstance(x,(int,float)) and math.isfinite(x) for x in (event,available,asof)) and event<=available<=asof and asof-event<=max_age

def _clip(x):
    return max(-1.,min(1.,x))

def macro_score(row,asof):
    if not _valid(row,asof,7*86400):
        return None
    # Changes in broad dollar index (%) and real yield (percentage points).
    dollar,yield_change=row.get("dollar_change_pct"),row.get("real_yield_change_pp")
    if not all(isinstance(x,(int,float)) and math.isfinite(x) for x in (dollar,yield_change)):
        return None
    return (-_clip(dollar/1.)-_clip(yield_change/.25))/2

def liquidation_score(row,asof):
    if not _valid(row,asof,60):
        return None
    # Explicit forced execution direction, not ambiguous position-side labels.
    buy,sell=row.get("forced_buy_notional"),row.get("forced_sell_notional")
    if not all(isinstance(x,(int,float)) and math.isfinite(x) and x>=0 for x in (buy,sell)):
        return None
    total=buy+sell
    if not math.isfinite(total) or total<=0:
        return None
    return (buy-sell)/total
