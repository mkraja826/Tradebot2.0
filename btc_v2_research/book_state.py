"""Session-local Bybit order book reconstruction; resnapshot on invalid state."""
from decimal import Decimal
from btc_v2_research.orderbook import analyze

class BookState:
    def __init__(self,depth=50):
        if depth not in (50,200,1000):raise ValueError("unsupported book depth")
        self.topic=f"orderbook.{depth}.BTCUSDT"
        self.reset()
    def reset(self):
        self.bids={}
        self.asks={}
        self.update_id=None
        self.sequence=None
    def apply(self,message):
        try:
            if message.get("topic")!=self.topic:
                return None
            row=message["data"]
            if row["s"]!="BTCUSDT":
                raise ValueError("wrong symbol")
            uid,seq=int(row["u"]),int(row["seq"])
            kind=message["type"]
            if kind=="snapshot":
                bids,asks={},{}
            elif kind=="delta" and self.update_id is not None and uid>self.update_id and seq>self.sequence and uid!=1:
                bids,asks=self.bids.copy(),self.asks.copy()
            else:
                raise ValueError("resnapshot required")
            for target,key in ((bids,"b"),(asks,"a")):
                for p,q in row[key]:
                    p,q=Decimal(p),Decimal(q)
                    if not p.is_finite() or not q.is_finite() or p<=0 or q<0:
                        raise ValueError("invalid level")
                    if q==0:
                        target.pop(p,None)
                    else:
                        target[p]=q
                if len(target)>1000:
                    raise ValueError("book capacity exceeded")
            metrics=analyze(sorted(bids.items(),reverse=True),sorted(asks.items()))
            self.bids,self.asks=bids,asks
            self.update_id,self.sequence=uid,seq
            return {**metrics,"update_id":uid,"sequence":seq,"continuity":"monotonic_only","source_timestamp_ms":message.get("cts")}
        except Exception:
            self.reset()
            raise
