"""A single frozen research hypothesis. Only simulated entries are eligible."""
def decide(bar, f, threshold=25):
    if f is None:
        return {"side":0,"reason":"200 completed bars required","checks":{},"execution_eligible":False}
    checks={
        "trend_strength":f["adx"]>=threshold,
        "long_alignment":f["ema9"]>f["ema21"]>f["ema50"]>f["ema200"],
        "short_alignment":f["ema9"]<f["ema21"]<f["ema50"]<f["ema200"],
        "weekly_up":f["weekly_momentum"] is not None and f["weekly_momentum"]>0,
        "weekly_down":f["weekly_momentum"] is not None and f["weekly_momentum"]<0,
        "retest_up":f["retest_up"],"retest_down":f["retest_down"],
        "sweep_high":f["sweep_high"],"sweep_low":f["sweep_low"],
        "range_oversold":f["rsi"]<35,"range_overbought":f["rsi"]>65,
        "regime":f["regime"],"positive_atr":f["atr"]>0}
    side=0
    reason="no matching setup"
    if f["regime"] in ("trend","breakout") and checks["trend_strength"]:
        for direction,aligned,weekly,trigger,sweep in (
            (1,"long_alignment","weekly_up","retest_up","sweep_high"),
            (-1,"short_alignment","weekly_down","retest_down","sweep_low")):
            if checks[aligned] and checks[weekly] and checks[trigger] and not checks[sweep]:
                side,reason=direction,"trend breakout retest"
    elif f["regime"]=="range":
        if checks["sweep_low"] and checks["range_oversold"] and not checks["sweep_high"]:
            side,reason=1,"range low sweep"
        elif checks["sweep_high"] and checks["range_overbought"] and not checks["sweep_low"]:
            side,reason=-1,"range high sweep"
    elif f["regime"] in ("transition","high_volatility"):
        reason="regime excluded"
    if not checks["positive_atr"]:
        side,reason=0,"zero volatility"
    return {"side":side,"reason":reason,"checks":checks,"execution_eligible":False,
            "stop_distance":f["atr"]*(1 if f["regime"]=="range" else 1.5),
            "reward_multiple":1.25 if f["regime"]=="range" else 2.5,
            "missing_inputs":[k for k in ("oi_divergence","cvd_divergence") if f[k] is None]}
