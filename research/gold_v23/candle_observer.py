"""Descriptive candle flags. No call to the strategy classifier or data filters."""
from statistics import median
from .backtest_features import indicators


def observe(bars,coverage):
    if len(bars)<16:return {"status":"insufficient_history"}
    p,b=bars[-2:]
    atr=indicators(bars)[0]
    width=b.high-b.low
    wick=max(b.high-max(b.open,b.close),min(b.open,b.close)-b.low)
    prior=atr[-2]
    usual=median(x.volume for x in bars[-73:-1])
    excursion=max(abs(b.high-p.close),abs(b.low-p.close))
    flags=[]
    for label,active in (
        ("range_over_100",width>100),("large_excursion",prior>0 and excursion>10*prior),
        ("long_wick",prior>0 and wick>10*prior),
        ("flat",width==0),("repeated_ohlcv",(b.open,b.high,b.low,b.close,b.volume)==
                                           (p.open,p.high,p.low,p.close,p.volume)),
        ("atr_expansion",prior>0 and atr[-1]>=2*prior),
        ("zero_volume",b.volume==0),("volume_expansion",usual>0 and b.volume>=10*usual)):
        if active:flags.append(label)
    confirmed=[name for name,rows in coverage.get("sources",{}).items()
               if any(x.get("start")==b.start and x["status"]=="matches" for x in rows)]
    # Exact marginal change of the Wilder ATR. No counterfactual candle is generated.
    return dict(status="observed",start=b.start,flags=flags,high=b.high,low=b.low,
                open=b.open,close=b.close,volume=b.volume,range=width,wick=wick,
                excursion=excursion,median_volume=usual,prior_atr=prior,atr=atr[-1],
                atr_change=atr[-1]-prior,true_range_contribution=max(width,excursion)/14,
                tape_certified=b.prints is not None,matching_sources=confirmed)
