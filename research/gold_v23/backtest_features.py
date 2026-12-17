"""Causal reference-feature adapter for M25.

All parameters are fixed research hypotheses. Indicators use only completed
5m bars and fully completed UTC higher-timeframe groups. Actual trade-print
coverage (not candle volume or sampled flow) is required for VWAP and ORB.
"""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from math import sqrt
from . import (trend_pullback as tp,swing_continuation as sw,structure_breakout as sb,
    volatility_expansion as ve,vwap_mean_reversion as vw,opening_range_breakout as orb)
from .contracts import MarketUpdate,Decision
from .historical_backtest import Bar,Signal,STEP,valid_bar
from .market_features import Features,classify

def ema(xs,n):
    out=[];v=xs[0];alpha=2/(n+1)
    for x in xs:
        v+=alpha*(x-v);out.append(v)
    return out

def wilder(xs,n):
    out=[None]*(n-1)
    if len(xs)<n:return [None]*len(xs)
    v=sum(xs[:n])/n;out.append(v)
    for x in xs[n:]:
        v+=(x-v)/n;out.append(v)
    return out

def indicators(bars):
    closes=[b.close for b in bars]
    tr=[bars[0].high-bars[0].low];plus=[0.];minus=[0.];gain=[0.];loss=[0.]
    for a,b in zip(bars,bars[1:]):
        tr.append(max(b.high-b.low,abs(b.high-a.close),abs(b.low-a.close)))
        up=b.high-a.high;down=a.low-b.low
        plus.append(up if up>max(0,down) else 0.);minus.append(down if down>max(0,up) else 0.)
        gain.append(max(0.,b.close-a.close));loss.append(max(0.,a.close-b.close))
    atr=wilder(tr,14);p=wilder(plus,14);m=wilder(minus,14)
    dx=[100*abs(x-y)/(x+y) if x+y>0 else 0. for x,y in zip(p[13:],m[13:])]
    adx=wilder(dx,14)
    g=wilder(gain,14);l=wilder(loss,14)
    rsi=[None if x is None else 100*x/(x+y) if x+y>0 else 50. for x,y in zip(g,l)]
    fast=ema(closes,12);slow=ema(closes,26);macd=[x-y for x,y in zip(fast,slow)]
    sig=ema(macd,9)
    hist=[x-y for x,y in zip(macd,sig)]
    return atr,adx,rsi,ema(closes,9),ema(closes,21),hist

def grouped(bars,step):
    groups=[];n=step//STEP
    for i,b in enumerate(bars):
        if b.start%step or i+n>len(bars):continue
        window=bars[i:i+n]
        # A higher-timeframe candle is complete only when all real 5m slots exist.
        if any(x.start!=b.start+j*STEP for j,x in enumerate(window)):continue
        groups.append(Bar(b.start,b.open,max(x.high for x in window),min(x.low for x in window),
                          window[-1].close,sum(x.volume for x in window)))
    return groups

def pivots(bars):
    out=[]
    for i in range(2,len(bars)-2):
        b=bars[i];w=bars[i-2:i+3]
        if any(x.start!=w[0].start+j*STEP for j,x in enumerate(w)):continue
        if b.high>max(x.high for j,x in enumerate(w) if j!=2):out.append((b.end,1,b.high))
        if b.low<min(x.low for j,x in enumerate(w) if j!=2):out.append((b.end,-1,b.low))
    return out

def vwap_at(bars,anchor,boundary):
    """Compute only from a complete, ordered, causal window of actual prints."""
    if (type(anchor) is not int or type(boundary) is not int
        or not 0<=anchor<boundary or anchor%STEP or boundary%STEP):
        return None
    part=[b for b in bars if anchor<=b.start and b.end<=boundary]
    if len(part)!=(boundary-anchor)//STEP or not part:
        return None
    for i,b in enumerate(part):
        if b.start!=anchor+i*STEP or not valid_bar(b) or b.prints is None:
            return None
    return vw.from_trades((t for b in part for t in b.prints),anchor=anchor,boundary=boundary)


def orb_windows(end):
    day=datetime.fromtimestamp(end,timezone.utc).date()
    return tuple(w for d in (day-timedelta(days=1),day,day+timedelta(days=1))
                 for n in orb.ANCHORS if (w:=orb.session(n,d)) is not None
                 and w.start<=end<=w.exit_cutoff)

def bar5(b):return orb.Bar(b.end,b.open,b.high,b.low,b.close)

@dataclass(frozen=True)
class Context:
    atr:float
    prior_atr:float
    adx5:float
    adx15:float|None
    rsi:float
    prior_rsi:float
    ema9:float
    ema21:float
    prior_ema9:float
    hourly20:float|None
    hourly50:float|None
    mid_direction:int|None
    macd:float
    prior_macd:float
    width:float|None
    prior_width:float|None
    percentile:float|None
    squeeze:int
    contraction_streak:int
    pivots:tuple
    vwap:vw.Vwap|None
    prior_vwap:vw.Vwap|None
    windows:tuple

class NativeAdapter:
    """Cache one causal context per bar, bounded by caller's history window."""
    def __init__(self):
        self.cached_history=None
        self.cached_context=None
    def context(self,bars):
        # identity is safe because runner passes the same tuple per scan;
        # do not reuse cache across different histories ending at same timestamp.
        if bars is self.cached_history:return self.cached_context
        self.cached_history=bars;self.cached_context=None;self._session_vwaps={}
        if len(bars)<28:return None
        h=grouped(bars,3600);m=grouped(bars,900)
        atr,adx,rsi,e9,e21,macd=indicators(bars)
        ma,md,_,m9,m21,_=indicators(m) if len(m)>=28 else (None,[None],None,None,None,None)
        hc=[x.close for x in h]
        h20=ema(hc,20)[-1] if len(h)>=20 else None;h50=ema(hc,50)[-1] if len(h)>=50 else None
        mid=None if m9 is None else 1 if m9[-1]>m21[-1] else -1 if m9[-1]<m21[-1] else 0
        closes=[b.close for b in bars]
        def width(i):
            window=closes[i-19:i+1];mean=sum(window)/20
            return 4*sqrt(sum((v-mean)**2 for v in window)/20)
        widths=[width(i) for i in range(max(19,len(closes)-84),len(closes))]
        if min(atr[-2:])<=0:return None
        def percentile(i):
            prior=widths[max(0,i-60):i]
            return 100*sum(x<=widths[i] for x in prior)/len(prior)
        ix=len(widths)-2;perc=percentile(ix) if ix>=60 and min(widths[-2:])>0 else None;squeeze=0
        while ix>=60 and percentile(ix)<=25:
            squeeze+=1;ix-=1
        contraction=0
        for j in range(len(widths)-1,0,-1):
            if widths[j]>=widths[j-1]:break
            contraction+=1
        end=bars[-1].end;anchor=(end-1)//86400*86400
        v=vwap_at(bars,anchor,end);pv=vwap_at(bars,anchor,end-STEP)
        self.cached_context=Context(atr[-1],atr[-2],adx[-1],md[-1],rsi[-1],rsi[-2],
            e9[-1],e21[-1],e9[-2],h20,h50,mid,macd[-1],macd[-2],widths[-1] or None,widths[-2] or None,
            perc,squeeze,contraction,tuple(pivots(bars[-120:-1])),v,pv,orb_windows(end))
        return self.cached_context
    def session_vwap(self,bars,window):
        self.context(bars)
        if window.start not in self._session_vwaps:
            self._session_vwaps[window.start]=vwap_at(bars,window.start,bars[-1].end)
        return self._session_vwaps[window.start]
    def available(self,family,bars):
        x=self.context(bars)
        if x is None:return False
        if family==tp.FAMILY:return x.hourly50 is not None and x.adx15 is not None
        if family==sw.FAMILY:return len(bars)>=35
        if family==ve.FAMILY:return x.percentile is not None and len(bars)>=103
        if family==vw.FAMILY:return x.vwap is not None and x.prior_vwap is not None
        if family==orb.FAMILY:return any(w.range_end<=bars[-1].end<w.entry_cutoff
            and self.session_vwap(bars,w) is not None for w in x.windows)
        return True
    def spread(self,b,c):return b.close*2*c.half_spread_bps/10000
    def features(self,bars,c):
        x=self.context(bars)
        if x is None:return None
        b=bars[-1]
        f=Features(b.end,b.end,b.close,bars[-2].close,x.atr,b.close-self.spread(b,c)/2,
            b.close+self.spread(b,c)/2,prior_atr=x.prior_atr,ema9=x.ema9,ema21=x.ema21,
            hourly_ema20=x.hourly20,hourly_ema50=x.hourly50,mid_direction=x.mid_direction,
            adx5=x.adx5,adx15=x.adx15,macd=x.macd,prior_macd=x.prior_macd,
            bandwidth=x.width,prior_bandwidth=x.prior_width,compression_percentile=x.percentile,
            vwap=x.vwap.value if x.vwap else None,prior_vwap=x.prior_vwap.value if x.prior_vwap else None,
            sessions=x.windows,session_vwaps=tuple((w,v.value) for w in x.windows
                if (v:=self.session_vwap(bars,w)) is not None))
        # sessions may contain multiple dates for one family in edge cases;
        # windows are at most 3h long and do not overlap same session name.
        return f
    def regime(self,bars,x,c):
        if getattr(self,"_regime_key",None)!=(id(bars),c) or self._regime_bars is not bars:
            self._regime=classify(self.features(bars,c)).primary
            self._regime_key=(id(bars),c);self._regime_bars=bars
        return self._regime
    def signals(self,family,bars,c):
        x=self.context(bars)
        if x is None or not self.available(family,bars):return ()
        b=bars[-1];prev=bars[-2];a=x.atr;spread=self.spread(b,c)
        regime=self.regime(bars,x,c);out=[]
        prior=bars[-13:-1];lo=min(z.low for z in prior);hi=max(z.high for z in prior)
        for s in (1,-1):
            setup=None
            extreme=min(z.low for z in bars[-7:-1]) if s==1 else max(z.high for z in bars[-7:-1])
            target=max(z.high for z in bars[-73:-1]) if s==1 else min(z.low for z in bars[-73:-1])
            if family==tp.FAMILY:
                setup=tp.PullbackSetup(s,b.close,a,x.hourly20,x.hourly50,x.mid_direction,x.adx15,
                    x.ema9,x.ema21,prev.close,x.prior_ema9,b.open,b.close,extreme,target,
                    str(b.end))
            elif family==sw.FAMILY:
                impulses=[p for p in x.pivots if p[1]==s]
                if len(impulses)>=2:
                    old,cur=impulses[-2:]
                    after=[p for p in x.pivots if p[1]==-s and p[0]>cur[0]]
                    middle=[p for p in x.pivots if p[1]==-s and old[0]<p[0]<cur[0]]
                    if middle and after:
                        # Project the completed impulse. The more recent
                        # confirmed pullback defines invalidation and identity.
                        retr=after[-1][2];projection=cur[2]+s*1.5*abs(cur[2]-middle[-1][2])
                        setup=sw.SwingSetup(s,b.close,a,x.ema9,x.ema21,x.adx5,x.prior_macd,x.macd,
                            prev.close,b.close,old[2],middle[-1][2],cur[2],retr,projection,after[-1][0])
            elif family==sb.FAMILY:
                # Direct breakout variant; retest support remains native policy.
                setup=sb.BreakoutSetup(s,b.close,lo,hi,a,x.prior_atr,prev.close,
                    sb.Bar(b.open,b.high,b.low,b.close,b.end),b.end)
            elif family==ve.FAMILY and x.squeeze>=3:
                part=bars[-min(x.squeeze,12)-1:-1]
                setup=ve.ExpansionSetup(s,b.close,min(z.low for z in part),max(z.high for z in part),
                    x.prior_atr,a,x.prior_width,x.width,x.percentile,x.squeeze,prev.close,
                    b.open,b.high,b.low,b.close,b.close-prev.close,spread,b.end)
            elif family==vw.FAMILY and x.vwap and x.prior_vwap:
                setup=vw.ReversionSetup(s,b.close,x.prior_vwap,x.vwap,a,x.prior_atr,x.adx5,
                    x.prior_rsi,x.rsi,prev.low,prev.high,prev.close,b.open,b.high,b.low,b.close,spread,b.end)
            elif family==orb.FAMILY:
                for w in x.windows:
                    if not w.range_end<=b.end<w.entry_cutoff:continue
                    v=self.session_vwap(bars,w)
                    r=orb.opening_range(w,[bar5(z) for z in bars if w.start<=z.start and z.end<=w.range_end],as_of=b.end)
                    if v is not None and r is not None:
                        out.append(Signal(family,orb.OrbSetup(s,b.close,r,bar5(bars[-3]),bar5(prev),bar5(b),
                            b.end,a,v.value,b.close-prev.close,spread,b.end),regime))
            if setup is not None:out.append(Signal(family,setup,regime))
        return tuple(out)
    def manage(self,family,bars,a,c):
        x=self.context(bars);p=a.position.plan;s=p.side
        if x is None:return Decision("maintain","missing_adapter_features")
        b=bars[-1];prev=bars[-2];atr=x.atr;mark=b.close;spread=self.spread(b,c)
        cost=c.cost_per_unit(mark);n=a.bars
        active=[z for z in bars if z.start>=a.opened]
        def streak(pred):
            n=0
            for z in reversed(active):
                if not pred(z):break
                n+=1
            return n
        swing=min(z.low for z in bars[-3:]) if s==1 else max(z.high for z in bars[-3:])
        next_target=max(z.high for z in bars[-73:-1]) if s==1 else min(z.low for z in bars[-73:-1])
        if family==tp.FAMILY:
            m=MarketUpdate(mark,mark,atr,n,a.best_close,swing,next_target,
                trend_aligned=x.hourly50 is not None and x.mid_direction==s and s*(x.hourly20-x.hourly50)>0,
                structure_invalidated=s*(mark-a.signal.setup.pullback_extreme)<0,momentum_confirmed=s*x.macd>0,costs_per_unit=cost)
            return tp.manage(a.position,m,tick=c.tick)
        if family==sw.FAMILY:
            m=sw.SwingUpdate(mark,mark,atr,n,a.best_close,a.extreme,x.ema9,x.ema21,x.prior_macd,x.macd,
                a.since_progress,invalidated=s*(mark-a.signal.setup.retracement)<0,new_impulse=s*(mark-prev.close)>.2*atr,
                next_target=next_target,costs_per_unit=cost)
            return sw.manage(a.position,m,tick=c.tick)
        if family==sb.FAMILY:
            level=p.range_high if s==1 else p.range_low
            recent=bars[-4:-1];lo=min(z.low for z in recent);hi=max(z.high for z in recent)
            m=sb.BreakoutUpdate(mark,mark,atr,n,a.best_close,sum(s*(z.close-level)>0 for z in active),
                streak(lambda z:s*(z.close-level)<=0),rejection_confirmed=s*(mark-prev.close)<0,
                consolidation_low=lo,consolidation_high=hi,consolidation_break_confirmed=s*(mark-(hi if s==1 else lo))>.1*atr,
                costs_per_unit=cost)
            return sb.manage(a.position,m,tick=c.tick)
        if family==ve.FAMILY:
            m=ve.ExpansionUpdate(mark,mark,atr,x.width,x.prior_width,mark-prev.close,spread,n,a.best_close,a.extreme,
                min(n,x.contraction_streak),a.since_progress,fresh_expansion=x.width>=1.15*x.prior_width,
                next_barrier=next_target,costs_per_unit=cost)
            return ve.manage(a.position,m,tick=c.tick)
        if family==vw.FAMILY and x.vwap and x.prior_vwap:
            m=vw.ReversionUpdate(mark,mark,x.vwap,x.prior_vwap,atr,x.adx5,x.prior_rsi,x.rsi,spread,n,
                a.best_close,a.since_progress,streak(lambda z:s*(z.close-z.open)<0),swing,cost)
            return vw.manage(a.position,m,tick=c.tick)
        if family==orb.FAMILY:
            v=vwap_at(bars,p.window.start,b.end)
            if v:
                level=p.range_high if s==1 else p.range_low
                m=orb.OrbUpdate(b.end,b.end,mark,mark,atr,v.value,mark-prev.close,spread,n,a.best_close,
                    streak(lambda z:s*(z.close-level)<=0),a.since_progress,swing,
                    new_breakout_confirmed=s*(mark-prev.close)>.2*atr,next_barrier=next_target,costs_per_unit=cost)
                return orb.manage(a.position,m,tick=c.tick)
        return Decision("maintain","missing_trade_tape")

