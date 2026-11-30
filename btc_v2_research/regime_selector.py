"""Experimental regime routing, independent of execution."""
def select(context,weighted):
    regime=context.get("regime",{})
    trend=regime.get("trend")
    volatility=regime.get("volatility")
    side=weighted.get("side",0)
    candidates=context.get("candidates",{})
    if context.get("status")!="observed" or trend not in ("bullish","bearish","range_or_weak") or volatility not in ("low","normal","high"):
        return dict(side=0,reason="regime_unavailable",execution_eligible=False)
    if trend=="range_or_weak":
        allowed=("sweep_reversal",)
    elif volatility=="high":
        allowed=("breakout_retest",)
    else:
        allowed=("breakout_retest","continuation")
    checks={name:side in (-1,1) and candidates.get(name)==side for name in allowed}
    selected=next((name for name in allowed if checks[name]),None)
    return dict(side=side if selected else 0,strategy=selected,trend=trend,volatility=volatility,checks=checks,weighted=weighted,reason="candidate" if selected else "no_regime_compatible_signal",execution_eligible=False)
