"""Durable emergency-only demo position close. No bracket cancellation."""
import json
from dataclasses import asdict
from datetime import datetime, timezone
from .acknowledgement import acknowledge
from .delta_mapping import integer
from .v42 import STRATEGY

class EmergencyExit:
    def __init__(self, reader, ledger, config):
        self.reader, self.ledger, self.config = reader, ledger, config
        with ledger.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS v42_emergency_exits(
            owner_id TEXT PRIMARY KEY, close_id TEXT UNIQUE NOT NULL,
            payload TEXT NOT NULL, state TEXT NOT NULL, acknowledgement TEXT,
            order_id INTEGER UNIQUE)""")

    def snapshot(self):
        c = self.config
        return self.reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)

    def unresolved(self):
        with self.ledger.db() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM v42_emergency_exits WHERE state != 'resolved'").fetchall()]

    def owner(self, observed):
        entries = sorted(self.ledger.filled_entries(), key=lambda r:r["client_id"])
        if not entries:
            return None
        row = entries[-1]
        payload = json.loads(row["payload"])
        if payload.get("strategy") != STRATEGY or row["state"] not in ("closed","cancelled","canceled"):
            return None
        ack = acknowledge(payload, self.reader.lookup(row["client_id"]))
        if ack.order_id != row["order_id"] or ack.state not in ("closed","cancelled","canceled"):
            return None
        expected = ack.filled * (1 if payload["side"] == "buy" else -1)
        if not observed.signed_size or expected != observed.signed_size:
            return None
        when = datetime.strptime(row["client_id"], "cg-%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
        fills = self.reader.complete_fill_observation(start_time_us=int(when.timestamp())*1000000)
        # Fail closed on unknown/foreign fills, manual adjustments or ambiguous ownership.
        if not fills or any(integer(f["order_id"]) != ack.order_id or
                            f["side"] != payload["side"] or integer(f["size"]) <= 0 for f in fills):
            return None
        if sum(integer(f["size"]) for f in fills) != ack.filled:
            return None
        return row["client_id"]

    def record(self, row, order):
        payload = json.loads(row["payload"])
        ack = acknowledge(payload, order)
        with self.ledger.db() as c:
            old = c.execute("SELECT * FROM v42_emergency_exits WHERE owner_id=?", (row["owner_id"],)).fetchone()
            if old["order_id"] is not None and old["order_id"] != ack.order_id:
                raise ValueError("Emergency order ID changed")
            if old["acknowledgement"]:
                previous = json.loads(old["acknowledgement"])
                if ack.filled < previous["filled"]:
                    raise ValueError("Emergency fill regressed")
                if previous["state"] in ("closed","cancelled","canceled") and (
                    ack.state != previous["state"] or ack.filled != previous["filled"]):
                    raise ValueError("Emergency terminal order changed")
            c.execute("UPDATE v42_emergency_exits SET state=?, acknowledgement=?, order_id=? WHERE owner_id=?",
                (ack.state,json.dumps(asdict(ack),default=str),ack.order_id,row["owner_id"]))
        return ack

    def reconcile(self):
        for row in self.unresolved():
            try:
                ack = self.record(row, self.reader._broker.order(row["close_id"]))
                # Never re-send after a timeout or partial close. Native brackets remain active.
                if ack.state in ("closed","cancelled","canceled") and self.snapshot().flat:
                    if not self.reader.complete_order_observation():
                        with self.ledger.db() as c:
                            c.execute("UPDATE v42_emergency_exits SET state='resolved' WHERE owner_id=?", (row["owner_id"],))
            except Exception:
                # A transport uncertainty remains durably blocked for review.
                continue
        return not self.unresolved()

    def submit(self, decision):
        observed = self.snapshot()
        if (decision.get("status") != "emergency_exit_ready" or decision.get("strategy") != STRATEGY
                or decision.get("product_id") != observed.product_id or observed.flat
                or observed.signed_size != decision.get("signed_size")):
            return {"status":"emergency_position_changed","execution_effect":"none"}
        owner = self.owner(observed)
        if owner is None:
            return {"status":"emergency_ownership_unverified","execution_effect":"none"}
        if self.snapshot().signed_size != observed.signed_size:
            return {"status":"emergency_position_changed","execution_effect":"none"}
        close_id = "cx-" + owner[3:]
        payload = dict(product_id=observed.product_id, side="sell" if observed.signed_size > 0 else "buy",
            size=abs(observed.signed_size),order_type="market_order",reduce_only=True,client_order_id=close_id)
        with self.ledger.db() as c:
            if c.execute("SELECT 1 FROM v42_emergency_exits WHERE state != 'resolved'").fetchone():
                return {"status":"emergency_recovery_pending","execution_effect":"none"}
            claimed = c.execute("INSERT OR IGNORE INTO v42_emergency_exits VALUES(?,?,?,'uncertain',NULL,NULL)",
                (owner,close_id,json.dumps(payload,sort_keys=True))).rowcount
        if not claimed:
            return {"status":"emergency_already_attempted","execution_effect":"none"}
        row = {"owner_id":owner,"close_id":close_id,"payload":json.dumps(payload)}
        try:
            ack = self.record(row,self.reader._broker.submit_emergency_close(payload))
            return {"status":"emergency_submission_processed","execution_effect":"demo_reduce_only_attempt",
                    "acknowledgement":ack}
        except Exception:
            return {"status":"emergency_submission_uncertain","execution_effect":"demo_reduce_only_attempt"}
