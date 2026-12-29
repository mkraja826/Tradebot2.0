"""Unauthenticated, GET-only production XAUTUSD OHLC source; no order interface."""
from datetime import datetime, timedelta, timezone
import json
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlencode
from .indicators import Candle, confirmed

URL="https://api.india.delta.exchange/v2/history/candles"
FRAMES={"4h":14400,"5m":300}
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None
class ProductionGoldMarket:
    def __init__(self):
        self._opener=build_opener(NoRedirect)
    def candles(self,frame,cutoff,count=250):
        if cutoff.tzinfo is None or frame not in FRAMES or type(count) is not int or not 1<=count<=1998:
            raise ValueError("Invalid public data request")
        width=FRAMES[frame];end=int(cutoff.timestamp())
        query=urlencode({"symbol":"XAUTUSD","resolution":frame,"start":end-(count+1)*width,"end":end})
        request=Request(URL+"?"+query,headers={"Accept":"application/json","User-Agent":"recover-trading-public-research/4.3"},method="GET")
        with self._opener.open(request,timeout=10) as response:
            data=response.read(4_000_001)
        if len(data)>4_000_000:
            raise ValueError("Oversized public response")
        doc=json.loads(data)
        rows=doc.get("result")
        if doc.get("success") is not True or not isinstance(rows,list) or len(rows)>2000:
            raise ValueError("Malformed public candles")
        out=[]
        for row in rows:
            stamp=int(row["time"])
            if stamp%width:
                raise ValueError("Unaligned public candle")
            t=datetime.fromtimestamp(stamp+width,timezone.utc)
            if t<=cutoff:
                out.append(Candle(t,float(row["high"]),float(row["low"]),float(row["close"])))
        return confirmed(out,cutoff)[-count:]
