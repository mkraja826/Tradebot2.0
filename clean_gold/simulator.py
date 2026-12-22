"""In-memory simulated order lifecycle; no network or broker access."""
from decimal import Decimal

class Simulator:
    def __init__(self):
        self.orders={}
        self.active=None

    def submit(self,intent,fill_price):
        if intent.get("scope")!="demo" or intent.get("symbol")!="XAUTUSD" or intent.get("status")!="planned":
            raise ValueError("Invalid simulated intent")
        key=intent["client_order_id"]
        if key in self.orders:
            return dict(self.orders[key])
        if self.active is not None:
            raise ValueError("Position already open")
        p=Decimal(str(fill_price));d=Decimal(intent["stop_distance"])
        if not p.is_finite() or not d.is_finite() or min(p,d)<=0:
            raise ValueError("Invalid fill or distance")
        if intent["side"] not in ("buy","sell") or type(intent["size"]) is not int or intent["size"]<=0:
            raise ValueError("Invalid side or size")
        sign=1 if intent["side"]=="buy" else -1
        stop=p-sign*d;target=p+sign*3*d
        if min(stop,target)<=0:raise ValueError("Invalid bracket")
        record=dict(client_order_id=key,status="open",side=intent["side"],size=intent["size"],
                    fill_price=p,stop=stop,target=target,simulation=True)
        self.orders[key]=record
        self.active=key
        return dict(record)

    def observe_price(self,price):
        if self.active is None:return None
        p=Decimal(str(price))
        if not p.is_finite() or p<=0:raise ValueError("Invalid observation")
        row=self.orders[self.active]
        long=row["side"]=="buy"
        stop=p<=row["stop"] if long else p>=row["stop"]
        target=p>=row["target"] if long else p<=row["target"]
        if not (stop or target):return dict(row)
        row.update(status="closed",reason="stop" if stop else "target",exit_price=p if stop else row["target"])
        self.active=None
        return dict(row)
