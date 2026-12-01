"""OKX depth reconstruction, independent of execution."""
from decimal import Decimal
from btc_v2_research.okx_public import positive

class Depth:
    def __init__(self):
        self.reset()

    def reset(self):
        self.bids = {}
        self.asks = {}
        self.seq = None

    def apply(self, action, row):
        try:
            seq = int(row["seqId"])
            if action == "snapshot":
                bids, asks = {}, {}
            elif action == "update" and self.seq is not None and int(row["prevSeqId"]) == self.seq:
                bids, asks = self.bids.copy(), self.asks.copy()
            else:
                raise ValueError("depth_sequence_gap")
            for levels, updates in ((bids,row["bids"]),(asks,row["asks"])):
                for price, size, *_ in updates:
                    p = positive(price)
                    q = Decimal(size)
                    if not q.is_finite() or q < 0:
                        raise ValueError("invalid_depth_size")
                    if q == 0:
                        levels.pop(p,None)
                    else:
                        levels[p] = (price,size)
            if not bids or not asks or max(bids) >= min(asks):
                raise ValueError("invalid_book")
            if len(bids)>400 or len(asks)>400:
                raise ValueError("depth_bound_exceeded")
            # OKX retired JSON book CRC on 2026-06-23. Continuity
            # is verified by prevSeqId above, over the TLS stream.
            self.bids,self.asks,self.seq=bids,asks,seq
        except Exception:
            self.reset()
            raise

    def imbalance(self, bps=10):
        if self.seq is None:
            return None
        mid=(max(self.bids)+min(self.asks))/2
        band=mid*positive(bps)/10000
        low,high=mid-band,mid+band
        if min(self.bids)>low or max(self.asks)<high:
            return None
        b=sum(Decimal(v[1]) for p,v in self.bids.items() if p>=low)
        a=sum(Decimal(v[1]) for p,v in self.asks.items() if p<=high)
        return float((b-a)/(b+a)) if b+a else None
