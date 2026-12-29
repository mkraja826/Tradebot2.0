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

        self.ledger.record_protection_observation(
            ack.client_id, evidence
        )

        return evidence
