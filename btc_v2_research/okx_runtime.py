"""Isolated public intelligence runtime, without execution permissions."""
import asyncio
import json
import threading
from urllib.request import Request, urlopen
from btc_v2_research.okx_public import contract_value, INSTRUMENT
from btc_v2_research.okx_unified_stream import run
from btc_v2_research.unified_intelligence import Registry
from btc_v2_research.provider_workers import start

def discover():
    url="https://www.okx.com/api/v5/public/instruments?instType=SWAP&instId="+INSTRUMENT
    with urlopen(Request(url,headers={"User-Agent":"RecoverTrading/1.0"}),timeout=10) as response:
        raw=response.read(65537)
    if len(raw)>65536:
        raise ValueError("metadata_response_bound")
    payload=json.loads(raw)
    if payload.get("code")!="0" or len(payload["data"])!=1:
        raise ValueError("metadata_unavailable")
    row=payload["data"][0]
    if row.get("state")!="live" or row.get("settleCcy")!="USDT":
        raise ValueError("unexpected_instrument_state")
    return contract_value(row)

class Runtime:
    def __init__(self):
        self.registry=Registry()
        self.stop=threading.Event()
        self.workers=[]
        self.thread=None
        self.error=None

    def start(self):
        if self.thread is not None:
            raise RuntimeError("runtime_already_started")
        self.workers=start(self.registry,self.stop)
        self.thread=threading.Thread(target=self._market,daemon=True,name="btc-okx-market")
        self.thread.start()

    def _market(self):
        from websockets.asyncio.client import connect
        while not self.stop.is_set():
            try:
                multiplier=discover()
                self.error=None
                asyncio.run(run(self.registry,self.stop,multiplier,connect))
            except Exception as exc:
                self.error=type(exc).__name__
            finally:
                self.registry.reset_market()
            self.stop.wait(15)

    def close(self):
        self.stop.set()
        self.registry.reset_market()
        if self.thread is not None:
            self.thread.join(timeout=20)
        return not any(t.is_alive() for t in self.workers+([self.thread] if self.thread else []))
