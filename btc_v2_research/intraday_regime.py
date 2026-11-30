"""Descriptive research features, not entry gates."""
from statistics import median
import math

def regime(rows,n=14):
    if len(rows)<2*n+1:
        return {"status":"warmup"}
    rows=rows[-(6*n+1):]
    tr=[]; plus=[]; minus=[]
    for a,b in zip(rows,rows[1:]):
        h,l,c=float(b["high"]),float(b["low"]),float(a["close"])
        up=h-float(a["high"]); down=float(a["low"])-l
        tr.append(max(h-l,abs(h-c),abs(l-c)))
        plus.append(up if up>max(down,0) else 0.)
        minus.append(down if down>max(up,0) else 0.)
    def smooth(x):
        v=sum(x[:n])
        out=[v]
        for a in x[n:]:
            v=v-v/n+a
            out.append(v)
        return out
    ts,ps,ms=map(smooth,(tr,plus,minus))
    dx=[100*abs(p-m)/(p+m) if p+m else 0. for p,m in zip(ps,ms)]
    adx=sum(dx[:n])/n
    for d in dx[n:]:
        adx=(adx*(n-1)+d)/n
    pdi=100*ps[-1]/ts[-1] if ts[-1] else 0.
    mdi=100*ms[-1]/ts[-1] if ts[-1] else 0.
    atr=ts[-1]/n
    close=float(rows[-1]["close"])
    base=median(ts[:-1])/n
    ratio=atr/base if base else None
    if not all(math.isfinite(v) for v in (adx,pdi,mdi,atr,close)) or close<=0:
        raise ValueError("invalid regime inputs")
    trend="bullish" if adx>=25 and pdi>mdi else "bearish" if adx>=25 and mdi>pdi else "range_or_weak"
    volatility="unknown" if ratio is None else "high" if ratio>=1.5 else "low" if ratio<=.75 else "normal"
    return {"status":"observed","adx":adx,"plus_di":pdi,"minus_di":mdi,"atr_pct":100*atr/close,"atr_relative":ratio,"trend":trend,"volatility":volatility,"thresholds":"research_defaults"}
