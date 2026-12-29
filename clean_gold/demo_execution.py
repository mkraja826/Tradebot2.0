"""Demo-only bracket transport using the existing authenticated broker."""
from types import SimpleNamespace
from .demo_order import bracket_payload

class DemoExecution:
    def __init__(self,reader,ledger):
        from .demo_reader import DemoReader
        if type(reader) is not DemoReader:raise ValueError("Demo reader required")
        self.reader=reader;self.ledger=ledger
    def submit(self,day,intent,*,leverage,lot_step,min_lots):
        snapshot=self.reader.snapshot(leverage=leverage,lot_step=lot_step,min_lots=min_lots)
        if intent.get("strategy") in ("fib_1h","fib_1h_15m"):
            from .dual_fib_scanner import consumed
            from decimal import Decimal
            product = self.reader.product_id
            if product != 181689 or snapshot.product_id != product:
                raise ValueError("Fibonacci demo product mismatch")
            observed = self.reader._broker._request(
                "GET", f"/v2/products/{product}/orders/leverage", auth=True)
            if (str(observed["user_id"]) != str(self.reader.account_id)
                    or observed["product_id"] != product
                    or Decimal(str(observed["leverage"])) != 20):
                raise ValueError("Fibonacci demo leverage unverified")
            if self.ledger.unresolved() or self.reader.complete_order_observation():
                raise ValueError("Fibonacci shared slot unavailable")
            if intent.get("impulse_key") in consumed(self.ledger):
                raise ValueError("Fibonacci impulse already traded")
        payload=bracket_payload(intent,snapshot)
        cid=payload["client_order_id"]
        if not self.ledger.reserve(day,payload):
            return self.recover(cid)
        if not self.ledger.claim(cid):return self.recover(cid)
        wire=SimpleNamespace(product_id=payload["product_id"],side=payload["side"],
            size=payload["size"],stop_loss=payload["bracket_stop_loss_price"],
            take_profit=payload["bracket_take_profit_price"])
        row=self.reader._broker.submit_bracket(wire,cid)
        return self.ledger.record(cid,row)
    def recover(self,cid):
        record=self.ledger.get(cid)
        if record is None or record["state"]=="reserved":return None
        return self.ledger.record(cid,self.reader.lookup(cid))

    def check_fib_position(self, config):
        """Read the broker position and verify its fixed brackets, even while paused."""
        import json
        from decimal import Decimal
        from .acknowledgement import Acknowledgement

        snap = self.reader.snapshot(leverage=config.leverage, lot_step=config.lot_step,
                                    min_lots=config.min_lots)
        if snap.flat:
            return None
        blocked = {"status": "protection_unverified", "execution_effect": "none"}
        # Never look back past a newer entry to find a convenient matching fill.
        with self.ledger.db() as db:
            row = db.execute("SELECT * FROM demo_orders ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row or not row["acknowledgement"]:
            return blocked
        payload = json.loads(row["payload"])
        data = json.loads(row["acknowledgement"])
        if (payload.get("strategy") not in ("fib_1h", "fib_1h_15m")
                or payload["product_id"] != snap.product_id or snap.product_id != 181689
                or payload["side"] != ("buy" if snap.signed_size > 0 else "sell")
                or payload["client_order_id"] != row["client_id"] or data["client_id"] != row["client_id"]
                or data["order_id"] != row["order_id"] or data["state"] != row["state"]
                or data["filled"] != abs(snap.signed_size) or not data["average_fill"]):
            return blocked
        data["average_fill"] = Decimal(str(data["average_fill"]))
        evidence = self.observe_protection(payload, Acknowledgement(**data), snap.tick_size)
        if evidence["brackets_match"] and evidence["risk_reward"]["valid"]:
            return {"status": "fixed_brackets_verified", "execution_effect": "none"}
        return blocked

    def observe_protection(self, payload, ack, tick):
        """Inspect observed brackets without exchange mutations."""
        from .bracket_verification import verify_brackets
        from .protection import verify_protection

        if ack.filled <= 0 or ack.average_fill is None:
            return {"status": "awaiting_fill"}

        orders = self.reader.complete_order_observation()

        stop = payload["bracket_stop_loss_price"]
        target = payload["bracket_take_profit_price"]

        brackets = verify_brackets(
            orders,
            payload["product_id"],
            payload["side"],
            ack.filled,
            stop,
            target
        )

        ratio = verify_protection(
            payload["side"],
            ack.average_fill,
            stop,
            target,
            tick,
            strategy=payload.get("strategy")
        )

        evidence = {
            "status": "unverified",
            "brackets_match": brackets,
            "risk_reward": ratio,
            "filled": ack.filled
        }

        if payload.get("strategy") in ("fib_1h", "fib_1h_15m") and brackets and ratio["valid"]:
            evidence["status"] = "fixed_brackets_verified"
        self.ledger.record_protection_observation(
            ack.client_id, evidence
        )

        return evidence
