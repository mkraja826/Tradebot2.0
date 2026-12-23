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
