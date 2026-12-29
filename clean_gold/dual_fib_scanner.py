"""Demo-only dual Fibonacci scanner. No direct exchange mutations."""
from datetime import timezone, timedelta
import json
from .dual_fib import scan_frames,arbitrate,plan_order,HOUR,FAST
from .strategy import NY

def consumed(ledger):
    result=set()
    for row in ledger.filled_entries():
        raw=row.get("payload")
        if raw is None:raise ValueError("ledger payload missing")
        payload=json.loads(raw) if isinstance(raw,str) else raw
        if payload.get("strategy") in (HOUR,FAST):
            key=payload.get("impulse_key")
            if not isinstance(key,str):raise ValueError("dual impulse missing")
            result.add(key)
    return result

class DualFibScanner:
    def __init__(self,config,market,reader,ledger):
        self.config=config;self.market=market;self.reader=reader;self.ledger=ledger
    def scan(self,bar_open,bar_close):
        def no(status):return {"status":status,"execution_effect":"none"}
        c=self.config
        if bar_open.tzinfo is None or bar_close.tzinfo is None:raise ValueError("Aware timestamps required")
        if bar_close-bar_open!=timedelta(minutes=int(c.execution_frame[:-1])):raise ValueError("Execution frame mismatch")
        cutoff=int(bar_close.timestamp())
        if cutoff%900:return no("not_fibonacci_boundary")
        s=self.reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)
        if not s.flat:return no("occupied")
        if self.ledger.unresolved():return no("entry_pending")
        orders=self.reader.complete_order_observation()
        if orders:return no("open_orders")
        cid="cg-"+bar_close.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")
        if self.ledger.get(cid):return no("entry_already_recorded")
        frames={}
        for frame,minutes,count in (("1h",60,250),("15m",15,1000)):
            rows=self.market.candles(frame,bar_close,count=count)
            expected=cutoff//(minutes*60)*(minutes*60)
            if len(rows)<count or int(rows[-1].close_time.timestamp())!=expected:
                return no("market_data_unavailable")
            if any(b.close_time-a.close_time!=timedelta(minutes=minutes) for a,b in zip(rows,rows[1:])):
                return no("market_data_gap")
            # Open is not used by the EMA/Fib/ADX entry equation; existing Candle exposes HLC only.
            frames[minutes]=[(int(r.close_time.timestamp())-minutes*60,r.close,r.high,r.low,r.close) for r in rows]
        signals=scan_frames(frames,cutoff).get(cutoff,[])
        pick=arbitrate(signals,now=cutoff,account_verified=True,orders_complete=True,
                       signed_contracts=s.signed_size,open_order_count=len(orders),pending_entry=False,
                       consumed_impulses=consumed(self.ledger),demo=True)
        if pick["status"]!="selected":return no(pick["status"])
        intent=plan_order(pick["signal"],equity=s.equity,available_margin=s.available_margin,mark=s.mark,
                          contract_size=s.contract_size,tick_size=s.tick_size,lot_step=s.lot_step,
                          min_lots=s.min_lots,leverage=s.leverage)
        if intent["status"]!="planned":return no(intent["status"])
        intent.update(ny_date=bar_close.astimezone(NY).date().isoformat(),product_id=s.product_id)
        return intent
