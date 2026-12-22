"""Offline execution lifecycle using an explicitly simulated broker."""
from .demo_order import bracket_payload

class SimulatedBroker:
    def __init__(self):
        self.orders={}
        self.submissions=0
    def submit(self,payload):
        cid=payload["client_order_id"]
        if cid in self.orders:raise ValueError("Duplicate simulated order")
        self.submissions+=1
        row=dict(payload,id=self.submissions,state="pending",unfilled_size=payload["size"],average_fill_price=None)
        self.orders[cid]=row
        return dict(row)
    def lookup(self,cid):
        row=self.orders.get(cid)
        return dict(row) if row else None

class OfflineExecution:
    def __init__(self,ledger,broker):
        if type(broker) is not SimulatedBroker:raise ValueError("Simulated broker required")
        self.ledger=ledger;self.broker=broker
    def execute(self,day,intent,snapshot):
        payload=bracket_payload(intent,snapshot)
        cid=payload["client_order_id"]
        self.ledger.reserve(day,payload)
        if not self.ledger.claim(cid):
            return self.recover(cid)
        row=self.broker.submit(payload)
        return self.ledger.record(cid,row)
    def recover(self,cid):
        existing=self.ledger.get(cid)
        if existing is None or existing["state"]=="reserved":return None
        row=self.broker.lookup(cid)
        if row is None:return None
        return self.ledger.record(cid,row)
