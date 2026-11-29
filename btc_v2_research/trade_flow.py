"""Bybit public trade observations; not trading signals."""
from collections import deque
from btc_v2_research.derivatives import number

TOPIC="publicTrade.BTCUSDT"

class TradeFlow:
    def __init__(self,capacity=50000):
        self.rows=deque(maxlen=capacity)
        self.ids=set()
        self.evicted=0
    def ingest(self,message,now):
        if message.get("topic")!=TOPIC:
            return
        for row in message.get("data",[]):
            if row.get("s")!="BTCUSDT" or row.get("S") not in ("Buy","Sell"):
                continue
            ident=row.get("i")
            ts,price,size=(number(row.get(k),True) for k in ("T","p","v"))
            if not isinstance(ident,str) or not ident or ident in self.ids or None in (ts,price,size) or not -5<=now-ts/1000<=900:
                continue
            if len(self.rows)==self.rows.maxlen:
                self.ids.discard(self.rows[0][0])
                self.evicted+=1
            self.rows.append((ident,ts/1000,price,size,row["S"]))
            self.ids.add(ident)
    def summary(self,now):
        output={}
        for seconds in (60,300,900):
            rows=sorted((r for r in self.rows if 0<=now-r[1]<seconds),key=lambda r:r[1])
            buy=sum(r[3] for r in rows if r[4]=="Buy")
            sell=sum(r[3] for r in rows if r[4]=="Sell")
            output[str(seconds)]={"buy_btc":buy,"sell_btc":sell,"volume_delta_btc":buy-sell,
                "trade_count":len(rows),"large_trade_count":sum(r[2]*r[3]>=100000 for r in rows),
                "price_change_pct":(rows[-1][2]/rows[0][2]-1)*100 if len(rows)>1 else None}
        return {"windows":output,"capacity_evictions":self.evicted,"coverage":"observed_only"}
