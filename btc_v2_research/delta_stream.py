"""Public Delta India BTCUSD book and taker flow. Units are contracts."""
import asyncio
import heapq
import json
import time
import zlib
from decimal import Decimal

URL="wss://public-socket.india.delta.exchange"
CHANNELS=("ob_updates","trades")

class DeltaBook:
    def __init__(self):
        self.levels=[{},{}]
        self.sequence=None

    def apply(self,m):
        try:
            if m["type"]!="ob_updates" or m["sy"]!="BTCUSD":
                raise ValueError("unexpected channel or product")
            seq=m["seq"]
            if m["action"]=="snapshot":
                self.levels=[{},{}]
            elif m["action"]!="update" or self.sequence is None or seq!=self.sequence+1:
                raise ValueError("sequence gap")
            encoded=[]
            top=[]
            changes={}
            for levels,side in zip(self.levels,("a","b")):
                added=removed=Decimal(0)
                for price,size in m[side]:
                    p,q=Decimal(price),Decimal(size)
                    if not p.is_finite() or not q.is_finite() or p<=0 or q<0:
                        raise ValueError("invalid level")
                    old=levels.get(p)
                    delta=q-(Decimal(old[1]) if old else 0)
                    added+=max(delta,0)
                    removed+=max(-delta,0)
                    if q:
                        levels[p]=(price,size)
                    else:
                        levels.pop(p,None)
                if not levels or len(levels)>50000:
                    raise ValueError("invalid book depth")
                best=(heapq.nsmallest if side=="a" else heapq.nlargest)(10,levels)
                top.append(best[0])
                encoded.append(",".join(":".join(levels[key]) for key in best))
                changes[side]={"added_contracts":float(added),"removed_contracts":float(removed)}
            if top[1]>=top[0] or zlib.crc32("|".join(encoded).encode())!=m["cs"]:
                raise ValueError("book integrity failure")
            self.sequence=seq
            return {"sequence":seq,"ask":float(top[0]),"bid":float(top[1]),"checksum_verified":True,
                    "source_us":m["ts"],"last_update_changes":changes if m["action"]=="update" else None}
        except (ArithmeticError,ValueError,KeyError,TypeError):
            self.__init__()
            raise

async def run(emit):
    from websockets.asyncio.client import connect
    delay=1
    while True:
        book=DeltaBook()
        cvd=Decimal(0)
        count=0
        last={}
        try:
            async with connect(URL,open_timeout=10,ping_timeout=10,max_size=2_000_000,max_queue=64) as ws:
                await ws.send(json.dumps({"type":"subscribe","payload":{"channels":[
                    {"name":channel,"symbols":["BTCUSD"]} for channel in CHANNELS]}}))
                async for raw in messages(ws):
                    m=json.loads(raw)
                    kind=m.get("type")
                    if kind=="subscriptions":
                        if not all(any(row["name"]==name and "BTCUSD" in row["symbols"] for row in m["channels"])
                                   for name in CHANNELS):
                            raise ValueError("incomplete subscription")
                        continue
                    if kind not in CHANNELS:
                        raise ValueError("unexpected server message")
                    if kind=="ob_updates":
                        row=book.apply(m)
                    else:
                        size=Decimal(str(m["s"]))
                        if m["sy"]!="BTCUSD" or m["r"] not in ("m","t") or not size.is_finite() or size<=0:
                            raise ValueError("invalid trade")
                        cvd+=size if m["r"]=="t" else -size
                        count+=1
                        row={"session_cvd_contracts":float(cvd),"session_trade_messages":count,
                             "source_us":m["t"],"coverage":"observed messages; no unique trade ID"}
                    age=time.time()-row["source_us"]/1e6
                    now=time.monotonic()
                    if now-last.get(kind,-1e9)>=15:
                        emit({"status":"observed" if -5<=age<=30 else "stale","channel":kind,
                              "age_seconds":age,**row})
                        last[kind]=now
                    delay=1
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Includes WebSocket handshake and close exceptions.
            emit({"status":"reconnecting","error":type(exc).__name__,"retry_seconds":delay})
        await asyncio.sleep(delay)
        delay=min(60,delay*2)

async def messages(ws):
    while True:
        yield await asyncio.wait_for(ws.recv(),30)
