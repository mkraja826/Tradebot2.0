"""V4.3: confirmed 4H 20-bar breakout in EMA50 direction, demo only."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from .indicators import confirmed
from .strategy import NY
from .sizing import estimate

STRATEGY = "gold_trend_breakout_v43"
RISK = Decimal("0.05")
FEE = Decimal("0.0005")
SLIP = Decimal("0.0001")
MARGIN_CAP = Decimal("0.90")
REWARD = Decimal(10)
ACTIVATION = Decimal(3)

def align(value, tick, rounding):
    return (value / tick).to_integral_value(rounding=rounding) * tick

def signal(candles, cutoff):
    """Match the research recurrence; current completed candle never enters prior range."""
    rows = confirmed(candles, cutoff)
    if len(rows) < 50 or rows[-1].close_time != cutoff:
        return None
    if rows[-1].close_time - rows[-2].close_time != timedelta(hours=4):
        return None
    e = rows[0].close
    a = rows[0].high - rows[0].low
    p = rows[0].close
    for row in rows[1:]:
        e += (row.close - e) * 2 / 51
        tr = max(row.high-row.low, abs(row.high-p), abs(row.low-p))
        a += (tr-a)/14
        p = row.close
    last = rows[-1]
    window = rows[-21:-1]
    if len(window) != 20 or a <= 0:
        return None
    side = "buy" if last.close > max(c.high for c in window) and last.close > e else (
           "sell" if last.close < min(c.low for c in window) and last.close < e else None)
    if side is None:
        return None
    return {"side":side,"signal_close":Decimal(str(last.close)), "atr":Decimal(str(a)), "ema":Decimal(str(e))}

def risk_sizing(snapshot, stop):
    """Conservative two-leg quoted slippage reserve, 5% risk, 90% margin ceiling."""
    price = snapshot.mark
    dist = abs(price-stop)
    if dist <= 0 or dist >= price or snapshot.equity <= 0:
        return {"lots":Decimal(0)}
    return estimate(snapshot.equity, min(snapshot.available_margin,snapshot.equity*MARGIN_CAP),
        price,dist,snapshot.contract_size,snapshot.lot_step,snapshot.min_lots,RISK,snapshot.leverage,
        FEE, SLIP*(2*price+dist))

def build(snapshot, decision, boundary):
    if not snapshot.flat:
        return {"status":"hold","execution_effect":"none"}
    p=align(snapshot.mark,snapshot.tick_size,ROUND_HALF_UP)
    s=1 if decision["side"]=="buy" else -1
    raw_stop=decision["signal_close"]-s*decision["atr"]
    stop=align(raw_stop,snapshot.tick_size,ROUND_FLOOR if s>0 else ROUND_CEILING)
    distance=s*(p-stop)
    if min(stop,p)<=0 or distance<=0 or distance>=p or s*(snapshot.mark-stop)<=0:
        return {"status":"signal_stop_invalid_for_demo_mark","execution_effect":"none"}
    target=p+s*REWARD*distance
    if target<=0:
        return {"status":"invalid_target","execution_effect":"none"}
    sz=risk_sizing(snapshot,stop)
    if sz["lots"]<snapshot.min_lots:
        return {"status":"insufficient_size","execution_effect":"none"}
    if sz["lots"]!=sz["lots"].to_integral_value():
        raise ValueError("Integer contract quantity required")
    sz=dict(sz)
    sz["gross_target"]=sz["lots"]*snapshot.contract_size*distance*REWARD
    cid="cg-"+boundary.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")
    return {"status":"planned","scope":"demo","symbol":"XAUTUSD","strategy":STRATEGY,
        "ny_date":boundary.astimezone(NY).date().isoformat(),"client_order_id":cid,
        "product_id":snapshot.product_id,"side":decision["side"],"size":int(sz["lots"]),
        "order_type":"market_order","reference_price":str(p),"stop_loss":str(stop),
        "take_profit":str(target),"stop_distance":str(distance),"sizing":sz,"execution_effect":"none"}

class V43Scanner:
    def __init__(self, config, market, reader, ledger):
        if config.risk_fraction!=RISK or config.atr_multiplier!=1 or config.execution_frame!="5m":
            raise ValueError("V4.3 requires its fixed reviewed demo configuration")
        self.config,self.market,self.reader,self.ledger=config,market,reader,ledger

    def scan(self, bar_open, bar_close):
        if bar_open.tzinfo is None or bar_close.tzinfo is None or bar_close-bar_open!=timedelta(minutes=5):
            raise ValueError("Invalid completed scheduler candle")
        boundary=bar_close.astimezone(timezone.utc)
        if boundary.minute or boundary.second or boundary.microsecond or boundary.hour%4:
            return {"status":"waiting_4h_close","strategy":STRATEGY,"execution_effect":"none"}
        cid="cg-"+boundary.strftime("%Y%m%d%H%M%S")
        if self.ledger.get(cid):
            return {"status":"candle_order_exists","execution_effect":"none"}
        rows=self.market.candles("4h",boundary,count=400)
        if not rows or rows[-1].close_time!=boundary:
            return {"status":"data_unavailable","strategy":STRATEGY,"execution_effect":"none"}
        decision=signal(rows,boundary)
        if not decision:
            return {"status":"no_confirmed_breakout","strategy":STRATEGY,"execution_effect":"none"}
        c=self.config
        s=self.reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)
        if s.product_id!=c.product_id or s.account_id!=c.account_id:
            raise ValueError("Demo account or product mismatch")
        if not s.flat:
            return {"status":"hold","execution_effect":"none"}
        if self.reader.complete_order_observation():
            return {"status":"active_orders_present","execution_effect":"none"}
        return build(s,decision,boundary)

class V43Scheduler:
    """Retry public data during the same 5-minute entry window, not stale signals."""
    def __init__(self, scanner, frame):
        if frame!="5m":raise ValueError("V4.3 scheduler requires 5m")
        self.scanner,self.frame,self.last_close=scanner,frame,None
    def tick(self,now):
        from .scheduler import latest_bar
        start,end=latest_bar(now,self.frame)
        if self.last_close is not None and end<=self.last_close:
            return {"status":"already_scanned","execution_effect":"none"}
        result=self.scanner.scan(start,end)
        if result.get("status")!="data_unavailable":self.last_close=end
        return result
