"""Three independent research hypotheses using completed UTC candles."""
from bisect import bisect_right
from btc_v2_research.intraday_regime import regime

def ema(values,n):
    if len(values)<n:
        return None
    result=sum(values[:n])/n
    for value in values[n:]:
        result+=(value-result)*2/(n+1)
    return result

def completed(rows,step,asof):
    return rows[:bisect_right(rows,asof-step,key=lambda r:r["time"])]

def ema_series(values,n):
    out=[None]*min(len(values),n-1)
    if len(values)<n:
        return out
    result=sum(values[:n])/n
    out.append(result)
    for value in values[n:]:
        result+=(value-result)*2/(n+1)
        out.append(result)
    return out

class SignalCache:
    def __init__(self,five,fifteen,hour):
        self.rows=(five,fifteen,hour)
        self.ema=tuple({n:ema_series([float(r["close"]) for r in rows],n) for n in periods} for rows,periods in zip(self.rows,((9,),(9,21),(21,50))))

    def signal(self,asof):
        return signal(*self.rows,asof,cache=self)

def signal(five,fifteen,hour,asof,cache=None):
    a,b,c=(completed(rows,step,asof) for rows,step in ((five,300),(fifteen,900),(hour,3600)))
    if min(len(a),len(b))<22 or len(c)<50:
        return {"status":"warmup","execution_eligible":False}
    if any(asof-rows[-1]["time"]-step>=step for rows,step in ((a,300),(b,900),(c,3600))):
        return {"status":"stale","execution_eligible":False}
    close=lambda rows:[float(r["close"]) for r in rows]
    x,y,z=close(a),close(b),close(c)
    if cache is None:
        h21,h50=ema(z,21),ema(z,50)
        fast,slow=ema(y,9),ema(y,21)
        prev9,now9=ema(x[:-1],9),ema(x,9)
    else:
        h21,h50=(cache.ema[2][n][len(c)-1] for n in (21,50))
        fast,slow=(cache.ema[1][n][len(b)-1] for n in (9,21))
        prev9,now9=cache.ema[0][9][len(a)-2],cache.ema[0][9][len(a)-1]
    trend=1 if h21>h50 else -1 if h21<h50 else 0
    high=max(float(r["high"]) for r in b[-22:-2])
    low=min(float(r["low"]) for r in b[-22:-2])
    last=b[-1]
    tr=[max(float(b[i]["high"])-float(b[i]["low"]),abs(float(b[i]["high"])-y[i-1]),abs(float(b[i]["low"])-y[i-1])) for i in range(len(b)-14,len(b))]
    atr=sum(tr)/14
    continuation=trend if trend and trend*(fast-slow)>0 and trend*(x[-2]-prev9)<=0 and trend*(x[-1]-now9)>0 else 0
    retest=1 if trend==1 and y[-2]>high and float(last["low"])<=high<y[-1] else -1 if trend==-1 and y[-2]<low and float(last["high"])>=low>y[-1] else 0
    sweep_up=float(last["low"])<low<y[-1] and x[-1]>x[-2]
    sweep_down=float(last["high"])>high>y[-1] and x[-1]<x[-2]
    reversal=1 if sweep_up and not sweep_down else -1 if sweep_down and not sweep_up else 0
    return {"status":"observed","execution_eligible":False,"asof":asof,"atr":atr,"hour_trend":trend,"regime":regime(c),
            "candidates":{"continuation":continuation,"breakout_retest":retest,"sweep_reversal":reversal},
            "checks":{"ema9_15m":fast,"ema21_15m":slow,"prior_high":high,"prior_low":low,"sweep_up":sweep_up,"sweep_down":sweep_down}}
