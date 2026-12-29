"""V4.3 one-time fee-adjusted stop tightening; never edits a target or widens risk."""
import json
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from .acknowledgement import acknowledge
from .bracket_verification import verify_brackets
from .delta_mapping import integer
from .v43 import STRATEGY, FEE, SLIP, ACTIVATION, align

def fee_break_even(side, fill, tick):
    p=Decimal(str(fill));t=Decimal(str(tick))
    if side not in ("buy","sell") or not p.is_finite() or not t.is_finite() or min(p,t)<=0:
        raise ValueError("Invalid break-even inputs")
    # Expected exit fill, assuming the same fee on each side and adverse exit slippage.
    if side=="buy":
        return align(p*(1+FEE)/(1-FEE)/(1-SLIP),t,ROUND_CEILING)
    return align(p*(1-FEE)/(1+FEE)/(1+SLIP),t,ROUND_FLOOR)

def eligible_activation(side, fill, initial_stop, candle):
    sign=1 if side=="buy" else -1
    r=sign*(fill-initial_stop)
    if r<=0:return False
    extreme=Decimal(str(candle.high if sign>0 else candle.low))
    return sign*(extreme-fill)>=ACTIVATION*r

def status(v,effect="none"):
    return {"status":v,"strategy":STRATEGY,"execution_effect":effect}

class BreakEvenManager:
    def __init__(self,reader,ledger,config,market):
        self.reader,self.ledger,self.config,self.market=reader,ledger,config,market
        self.last_close=None
        with self.ledger.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS v43_stop_locks(
              owner_id TEXT PRIMARY KEY, stop_id INTEGER NOT NULL, stop_price TEXT NOT NULL,
              target_price TEXT NOT NULL, state TEXT NOT NULL)""")

    def snapshot(self):
        c=self.config
        return self.reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)

    def row(self,cid):
        with self.ledger.db() as c:
            r=c.execute("SELECT * FROM v43_stop_locks WHERE owner_id=?",(cid,)).fetchone()
        return dict(r) if r else None

    def set_state(self,cid,old,new):
        with self.ledger.db() as c:
            return c.execute("UPDATE v43_stop_locks SET state=? WHERE owner_id=? AND state=?",(new,cid,old)).rowcount==1

    def pending(self):
        with self.ledger.db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM v43_stop_locks WHERE state IN ('triggered','uncertain')")]

    def owner(self,s):
        entries=sorted(self.ledger.filled_entries(),key=lambda r:r["client_id"])
        if not entries:return None
        row=entries[-1];payload=json.loads(row["payload"])
        if payload.get("strategy")!=STRATEGY or row["state"] not in ("closed","cancelled","canceled"):
            return None
        ack=acknowledge(payload,self.reader.lookup(row["client_id"]))
        if ack.order_id!=row["order_id"] or ack.state not in ("closed","cancelled","canceled") or ack.average_fill is None:
            return None
        sign=1 if payload["side"]=="buy" else -1
        if s.signed_size!=sign*ack.filled or ack.filled<=0:return None
        t=datetime.strptime(row["client_id"],"cg-%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        fills=self.reader.complete_fill_observation(start_time_us=int(t.timestamp())*1000000)
        if not fills or any(integer(f["order_id"])!=ack.order_id or f["side"]!=payload["side"] or integer(f["size"])<=0 for f in fills):
            return None
        if sum(integer(f["size"]) for f in fills)!=ack.filled:return None
        return row["client_id"],payload,ack,t

    def tick(self,now,*,submission_enabled,entry_gate):
        boundary=datetime.fromtimestamp(int(now.timestamp())//300*300,timezone.utc)
        if self.last_close is not None and boundary<=self.last_close:return None
        result=self.process(boundary,submission_enabled=submission_enabled,entry_gate=entry_gate)
        self.last_close=boundary
        return result

    def process(self,boundary,*,submission_enabled,entry_gate):
        s=self.snapshot()
        if s.product_id!=self.config.product_id or s.account_id!=self.config.account_id:
            return status("v43_scope_unverified")
        if s.flat:
            pending=self.pending()
            if pending:
                if self.reader.complete_order_observation():
                    return status("v43_stop_recovery_pending")
                if submission_enabled:
                    for row in pending:self.set_state(row["owner_id"],row["state"],"retired")
            return None
        own=self.owner(s)
        if not own:return status("v43_position_ownership_unverified")
        cid,p,ack,entry_boundary=own
        if any(x["owner_id"]!=cid for x in self.pending()):
            return status("v43_other_stop_recovery_pending")
        initial=Decimal(p["bracket_stop_loss_price"]);target=Decimal(p["bracket_take_profit_price"])
        sign=1 if p["side"]=="buy" else -1
        fill=ack.average_fill
        lock=fee_break_even(p["side"],fill,s.tick_size)
        if sign*(fill-initial)<=0 or sign*(target-lock)<=0 or sign*(lock-initial)<=0:
            return status("v43_invalid_protection_geometry")
        orders=self.reader.complete_order_observation()
        row=self.row(cid)
        if row and (Decimal(row["stop_price"])!=lock or Decimal(row["target_price"])!=target):
            return status("v43_lock_identity_mismatch")
        if row and verify_brackets(orders,s.product_id,p["side"],ack.filled,lock,target):
            sl=next(o for o in orders if o.get("product_id")==s.product_id and o.get("stop_order_type")=="stop_loss_order")
            if sl["id"]!=row["stop_id"]:return status("v43_lock_identity_mismatch")
            if submission_enabled and row["state"] in ("uncertain","triggered"):
                self.set_state(cid,row["state"],"confirmed")
            return status("v43_break_even_locked")
        if row and row["state"] in ("confirmed","uncertain","retired"):
            return status("v43_stop_recovery_pending")
        if not verify_brackets(orders,s.product_id,p["side"],ack.filled,initial,target):
            return status("v43_original_bracket_unverified")
        sl=next(o for o in orders if o.get("product_id")==s.product_id and o.get("stop_order_type")=="stop_loss_order")
        if row and sl["id"]!=row["stop_id"]:return status("v43_lock_identity_mismatch")
        if not row:
            # Don't use the candle containing the entry (which may contain pre-fill extremes).
            # Recover recent completed source history after restarts; never guess missing highs/lows.
            since=entry_boundary if self.last_close is None else max(entry_boundary,self.last_close)
            count=min(1998,max(2,int((boundary-since).total_seconds()/300)+1))
            bars=self.market.candles("5m",boundary,count=count)
            hit=any(b.close_time>entry_boundary+timedelta(minutes=5) and b.close_time<=boundary
                    and eligible_activation(p["side"],fill,initial,b) for b in bars)
            if not hit:return status("v43_wait_3r")
            if not submission_enabled or entry_gate is None:return status("v43_break_even_preview")
            try:entry_gate.observe()
            except (OSError,ValueError,TypeError,KeyError):return status("v43_release_unverified")
            with self.ledger.db() as c:
                c.execute("INSERT OR IGNORE INTO v43_stop_locks VALUES(?,?,?,?,?)",
                    (cid,sl["id"],str(lock),str(target),"triggered"))
            row=self.row(cid)
        if not submission_enabled or entry_gate is None:return status("v43_break_even_preview")
        try:entry_gate.observe()
        except (OSError,ValueError,TypeError,KeyError):return status("v43_release_unverified")
        fresh=self.snapshot()
        if fresh.signed_size!=s.signed_size or fresh.product_id!=s.product_id:
            return status("v43_position_changed")
        if sign*(fresh.mark-lock)<fresh.tick_size:
            return status("v43_break_even_wait_price")
        before=self.reader.complete_order_observation()
        if not verify_brackets(before,s.product_id,p["side"],ack.filled,initial,target):
            return status("v43_original_bracket_unverified")
        active=next(o for o in before if o.get("product_id")==s.product_id and o.get("stop_order_type")=="stop_loss_order")
        if active["id"]!=row["stop_id"]:return status("v43_lock_identity_mismatch")
        # Durable at-most-once attempt. A lost response requires readback, never a blind retry.
        if not self.set_state(cid,"triggered","uncertain"):return status("v43_stop_recovery_pending")
        try:
            self.reader._broker.amend_v43_stop(product_id=s.product_id,order_id=active["id"],stop_price=lock)
            after=self.reader.complete_order_observation()
            if verify_brackets(after,s.product_id,p["side"],ack.filled,lock,target):
                observed=next(o for o in after if o.get("product_id")==s.product_id and o.get("stop_order_type")=="stop_loss_order")
                if observed["id"]==active["id"]:
                    self.set_state(cid,"uncertain","confirmed")
                    return status("v43_break_even_locked","demo_stop_amendment")
        except Exception:
            pass
        return status("v43_stop_recovery_pending","demo_stop_amendment_attempt")
