"""Closed-bar features. All windows end at the decision bar or earlier."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isfinite, log
from statistics import mean, pstdev

@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float

    def __post_init__(self):
        if (not all(isfinite(x) for x in (self.open,self.high,self.low,self.close,self.volume))
            or self.volume < 0 or not 0 < self.low <= min(self.open,self.close)
            or self.high < max(self.open,self.close)):
            raise ValueError(f"invalid candle on {self.day}")

def smooth(values, period, alpha):
    result = [None] * len(values)
    if len(values) >= period:
        result[period-1] = mean(values[:period])
    for i in range(period,len(values)):
        result[i] = result[i-1] + alpha * (values[i]-result[i-1])
    return result

def vwap(bars):
    total = sum(b.volume for b in bars)
    return sum((b.high+b.low+b.close)/3*b.volume for b in bars)/total if total else None

def disagreement(a,b):
    if a is None or b is None or a == 0 or b == 0:
        return None
    return (a>0) != (b>0)

def features(bars):
    closes = [b.close for b in bars]
    ema = {p:smooth(closes,p,2/(1+p)) for p in (9,21,50,200)}
    tr,up,down,gain,loss=[],[],[],[],[]
    for prev,b in zip(bars,bars[1:]):
        if (b.day-prev.day).days != 1:
            raise ValueError(f"daily gap at {b.day}")
        tr.append(max(b.high-b.low,abs(b.high-prev.close),abs(b.low-prev.close)))
        hi,lo=b.high-prev.high,prev.low-b.low
        up.append(max(0,hi) if hi>lo else 0)
        down.append(max(0,lo) if lo>hi else 0)
        gain.append(max(0,b.close-prev.close))
        loss.append(max(0,prev.close-b.close))
    atr,pos,neg,g,l=[smooth(x,14,1/14) for x in (tr,up,down,gain,loss)]
    dx=[100*abs(p-n)/(p+n) if p+n else 0 for p,n in zip(pos[13:],neg[13:])]
    adx=smooth(dx,14,1/14)
    output=[]
    last_high=last_low=None
    week_closes=[]
    for i,b in enumerate(bars):
        if b.day.weekday()==6 and i>=6:
            week_closes.append(b.close)
        if i>=4:
            pivot=bars[i-2]
            neighbors=bars[i-4:i-2]+bars[i-1:i+1]
            if all(pivot.high>x.high for x in neighbors):
                last_high=pivot.high
            if all(pivot.low<x.low for x in neighbors):
                last_low=pivot.low
        if i<199:
            output.append(None)
            continue
        recent=bars[i-20:i]
        prior=bars[i-21:i-1]
        floor,ceiling=min(x.low for x in recent),max(x.high for x in recent)
        prior_high,prior_low=max(x.high for x in prior),min(x.low for x in prior)
        rsi=50 if g[i-1]+l[i-1]==0 else 100*g[i-1]/(g[i-1]+l[i-1])
        returns=[log(y.close/x.close) for x,y in zip(recent,bars[i-19:i+1])]
        vol=pstdev(returns)
        regime=("high_volatility" if atr[i-1]/b.close>=0.07 else
                "breakout" if b.close>ceiling or b.close<floor else
                "trend" if adx[i-14]>=25 else "range" if adx[i-14]<20 else "transition")
        # A bar-level proxy assigns each bar's volume to its typical-price bin.
        window=recent[1:]+[b]
        bottom=min(x.low for x in window)
        step=(max(x.high for x in window)-bottom)/12
        profile=defaultdict(float)
        for x in window:
            k=min(11,int(((x.high+x.low+x.close)/3-bottom)/step)) if step else 0
            profile[k]+=x.volume
        week=bars[i-b.day.weekday():i+1]
        output.append({**{f"ema{p}":e[i] for p,e in ema.items()},
            "atr":atr[i-1],"adx":adx[i-14],"rsi":rsi,"vwap20_proxy":vwap(window),
            "week_anchored_vwap_proxy":vwap(week),"support":floor,"resistance":ceiling,
            "swing_high":last_high,"swing_low":last_low,"regime":regime,
            "sweep_low":b.low<floor<b.close,"sweep_high":b.high>ceiling>b.close,
            "retest_up":recent[-1].close>prior_high and b.low<=prior_high<=b.close,
            "retest_down":recent[-1].close<prior_low and b.high>=prior_low>=b.close,
            "momentum20":b.close/recent[0].close-1,"volatility20":vol,
            "weekly_momentum":week_closes[-1]/week_closes[-5]-1 if len(week_closes)>=5 else None,
            "volume_profile":dict(profile),"bin_low":bottom,"bin_width":step,
            "volume_divergence":disagreement(b.close-recent[-1].close,b.volume-recent[-1].volume),
            "oi_divergence":None,"cvd_divergence":None})
    return output
