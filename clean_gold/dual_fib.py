"""Offline dual Fibonacci signal module. No broker I/O or submission."""
import collections, math
from decimal import Decimal, ROUND_DOWN, ROUND_CEILING, ROUND_FLOOR
from datetime import datetime,timezone

HOUR="fib_1h"
FAST="fib_1h_15m"

def scan_frames(frames, cutoff):
    """frames: closed native OHLC tuples (UTC open epoch, O,H,L,C).
    cutoff is a UTC epoch. Returns all eligible signals keyed by close epoch.
    Uses the exact frozen research indicator equations, no future candles.
    """
    cache={}
    clean={}
    for f in (15,60):
        rows=[]
        for raw in frames[f]:
            t,o,h,l,c=(int(raw[0]),*map(float,raw[1:5]))
            if t+f*60>cutoff:continue
            if t%(f*60) or not all(math.isfinite(v) for v in (o,h,l,c)) or not 0<l<=min(o,c)<=max(o,c)<=h:
                raise ValueError("invalid candle")
            rows.append((t,o,h,l,c,0.,0))
        if any(a[0]>=b[0] for a,b in zip(rows,rows[1:])):raise ValueError("unordered or duplicate bars")
        clean[f]=rows
    def aggregate(frame):return clean[frame]

    def states(frame):
        if frame in cache:return cache[frame]
        bars=aggregate(frame);out=[];last_hi=last_lo=None;bull=bear=None;atr=None;ema=None;pivots=collections.deque()
        for i,b in enumerate(bars):
            t,o,h,l,c,v,k=b;prev=bars[i-1] if i else b
            if i and t-prev[0]!=frame*60:
                last_hi=last_lo=bull=bear=atr=ema=None;pivots.clear()
            tr=max(h-l,abs(h-prev[4]),abs(l-prev[4]))
            atr=tr if atr is None else (13*atr+tr)/14
            ema=c if ema is None else ema+(2/51)*(c-ema)
            if i>=10 and t-bars[i-10][0]==10*frame*60:
                j=i-5;p=bars[j];w=bars[i-10:i+1]
                ph=p[2]==max(q[2] for q in w) and sum(q[2]==p[2] for q in w)==1
                pl=p[3]==min(q[3] for q in w) and sum(q[3]==p[3] for q in w)==1
                if ph and not pl:
                    if last_lo and last_lo[0]<j and p[2]>last_lo[1] and min(q[3] for q in bars[j:i+1])>last_lo[1]:bull=(j,last_lo[1],p[2],last_lo[0])
                    last_hi=(j,p[2]);pivots.append((j,p[2]))
                elif pl and not ph:
                    if last_hi and last_hi[0]<j and last_hi[1]>p[3] and max(q[2] for q in bars[j:i+1])<last_hi[1]:bear=(j,p[3],last_hi[1],last_hi[0])
                    last_lo=(j,p[3]);pivots.append((j,p[3]))
            if bull and l<=bull[1]:bull=None
            if bear and h>=bear[2]:bear=None
            while pivots and pivots[0][0]<i-120:pivots.popleft()
            direction=0
            if i>=50 and t-bars[i-50][0]==50*frame*60:
                old=out[-3]['ema']
                direction=1 if c>ema>old else -1 if c<ema<old else 0
            body=abs(c-o)
            bullpa=c>o and (min(o,c)-l>=body or (prev[4]<prev[1] and c>=prev[1] and o<=prev[4]) or c>prev[2])
            bearpa=c<o and (h-max(o,c)>=body or (prev[4]>prev[1] and c<=prev[1] and o>=prev[4]) or c<prev[3])
            out.append(dict(start=t,end=t+frame*60,k=k,hi=h,lo=l,close=c,atr=atr,ema=ema,trend=direction,bullpa=bullpa,bearpa=bearpa,bull=bull,bear=bear,pivots=tuple(pivots)))
        cache[frame]=out;return out
    def ema_series(bars,length):
        ema=None;out=[];run=0;prior=None
        for i,b in enumerate(bars):
            if prior is not None and b['start']!=prior['end']:ema=None;run=0
            ema=b['close'] if ema is None else ema+(2/(length+1))*(b['close']-ema)
            run+=1
            trend=0
            if run>=max(length,4) and i>=3:
                old=out[-3][0]
                trend=1 if b['close']>ema>old else -1 if b['close']<ema<old else 0
            out.append((ema,trend));prior=b
        return out
    def generate(anchor,entry,length):
        higher=states(anchor);lower=states(entry);emas=ema_series(higher,length);j=-1;dead=set()
        out={r:{} for r in (.382,.5,.618,'all')}
        for b in lower:
            while j+1<len(higher) and higher[j+1]['end']<=b['start']:j+=1
            if j<0:continue
            a=higher[j];ema,side=emas[j]
            for s,name in ((1,'bull'),(-1,'bear')):
                leg=a[name]
                if leg:
                    sid,lo,hi,origin=leg
                    if (s==1 and b['lo']<=lo) or (s==-1 and b['hi']>=hi):dead.add((s,sid))
            if not side or not b['atr']:continue
            if (b['close']<=ema if side==1 else b['close']>=ema):continue
            leg=a['bull' if side==1 else 'bear']
            if not leg:continue
            sid,lo,hi,origin=leg
            if (side,sid) in dead:continue
            k=b['end']
            stop=b['lo']-.2*b['atr'] if side==1 else b['hi']+.2*b['atr']
            for ratio in (.5,):
                f=hi-(hi-lo)*ratio if side==1 else lo+(hi-lo)*ratio
                hit=b['lo']<=f<b['close'] if side==1 else b['close']<f<=b['hi']
                if not hit:continue
                sig=(side,stop,ratio,sid);out[ratio][k]=sig;out['all'][k]=sig
        return out
    def adx_series(bars,p=14,seconds=3600):
        out=[];tr_s=up_s=dn_s=None;dx_seed=[];adx=None;trs=[];ups=[];dns=[]
        for i,b in enumerate(bars):
            if not i or b[0]-bars[i-1][0]!=seconds:
                tr_s=up_s=dn_s=adx=None;trs=[];ups=[];dns=[];dx_seed=[];out.append(None);continue
            prev=bars[i-1]
            up=b[2]-prev[2];dn=prev[3]-b[3]
            plus=up if up>dn and up>0 else 0
            minus=dn if dn>up and dn>0 else 0
            tr=max(b[2]-b[3],abs(b[2]-prev[4]),abs(b[3]-prev[4]))
            if tr_s is None:
                trs.append(tr);ups.append(plus);dns.append(minus)
                if len(trs)<p:out.append(None);continue
                tr_s=sum(trs);up_s=sum(ups);dn_s=sum(dns)
            else:
                tr_s=tr_s-tr_s/p+tr;up_s=up_s-up_s/p+plus;dn_s=dn_s-dn_s/p+minus
            pdi=100*up_s/tr_s if tr_s else 0;mdi=100*dn_s/tr_s if tr_s else 0
            dx=100*abs(pdi-mdi)/(pdi+mdi) if pdi+mdi else 0
            if adx is None:
                dx_seed.append(dx)
                if len(dx_seed)==p:adx=sum(dx_seed)/p
            else:adx=(adx*(p-1)+dx)/p
            out.append((adx,pdi,mdi) if adx is not None else None)
        return out
    results={}
    anchor=states(60)
    for frame,strategy in ((60,HOUR),(15,FAST)):
        sig=generate(60,frame,50)[.5]
        b=states(frame);a=adx_series(aggregate(frame),seconds=frame*60)
        i=-1
        for t,v in sorted(sig.items()):
            while i+1<len(b) and b[i+1]["end"]<=t:i+=1
            side,stop,level,j=v
            if i<0 or b[i]["end"]!=t or a[i] is None:continue
            strength,pdi,mdi=a[i]
            if strength<20 or side*(pdi-mdi)<=0:continue
            anchor_time=anchor[j]["start"]
            signal=dict(strategy=strategy, signal_time=t, side=side, stop=stop,
                        impulse_key=f"{side}:{anchor_time}", anchor_index=j,
                        fib=level, adx=strength, plus_di=pdi, minus_di=mdi)
            results.setdefault(t,[]).append(signal)
    return results

def arbitrate(candidates, *, now, account_verified, orders_complete, signed_contracts,
              open_order_count, pending_entry, consumed_impulses=(), demo=True):
    """Shared entry slot; returns one candidate or a non-executing reason."""
    if not demo or not account_verified or not orders_complete:
        return {"status":"account_unverified"}
    if signed_contracts!=0 or open_order_count!=0 or pending_entry:
        return {"status":"occupied"}
    eligible=[x for x in candidates if 0<=now-x["signal_time"]<60 and x["impulse_key"] not in consumed_impulses]
    if not eligible:return {"status":"no_signal"}
    if len({x["side"] for x in eligible})>1:return {"status":"conflict"}
    # Higher-timeframe direct signal wins a same-direction simultaneous tie.
    choice=min(eligible,key=lambda x:(x["strategy"]!=HOUR,-x["signal_time"]))
    return {"status":"selected","signal":choice}

def plan_order(signal, *, equity, available_margin, mark, contract_size, tick_size,
               lot_step=1, min_lots=1, fee_rate="0.0005", leverage=20):
    """Deterministic demo intent: 50% equity margin, 20x, fixed 10R,
    skip rather than resize on planned risk >5% (including costs).
    Actual fills/funding/liquidation not guaranteed."""
    D=lambda x:Decimal(str(x))
    e,m,p,c,t,step,mn,f,l=map(D,(equity,available_margin,mark,contract_size,tick_size,lot_step,min_lots,fee_rate,leverage))
    if not all(x.is_finite() for x in (e,m,p,c,t,step,mn,f,l)) or min(e,p,c,t,step,mn)<=0 or m<0 or f<0 or l!=20:
        return {"status":"bad_sizing_inputs"}
    side=signal["side"]
    if side not in (-1,1):return {"status":"bad_side"}
    stop=(D(signal["stop"])/t).to_integral_value(rounding=ROUND_FLOOR if side==1 else ROUND_CEILING)*t
    entry=(p/t).to_integral_value(rounding=ROUND_CEILING if side==1 else ROUND_FLOOR)*t
    dist=side*(entry-stop)
    if not dist.is_finite() or dist<=0 or stop<=0:return {"status":"invalid_stop"}
    target=entry+side*10*dist
    if target<=0:return {"status":"invalid_target"}
    lots=((e*D(".5")*l/(entry*c))/step).to_integral_value(rounding=ROUND_DOWN)*step
    if lots<mn or lots!=lots.to_integral_value():return {"status":"insufficient_size"}
    # Budget both entry and stop-fill slippage at one basis point per side.
    slippage_dist=entry*D(".0001")+stop*D(".0001")
    expected_risk=lots*c*(dist+slippage_dist+f*(entry+stop+slippage_dist))
    reserve=lots*c*(entry/l+f*(entry+stop+slippage_dist))
    if expected_risk>e*D(".05"):return {"status":"risk_limit"}
    if reserve>m:return {"status":"insufficient_margin"}
    close=datetime.fromtimestamp(signal["signal_time"],timezone.utc)
    return dict(status="planned",scope="demo",symbol="XAUTUSD",strategy=signal["strategy"],
                impulse_key=signal["impulse_key"],client_order_id="cg-"+close.strftime("%Y%m%d%H%M%S"),
                side="buy" if side==1 else "sell",size=int(lots),order_type="market_order",
                stop_loss=str(stop),take_profit=str(target),reference_price=str(entry),
                stop_distance=str(dist),sizing=dict(lots=lots,risk_budget=e*D(".05"),
                estimated_stop_cost=expected_risk,gross_target=lots*c*dist*10,
                estimated_margin_with_fee_reserve=reserve),execution_effect="none")
