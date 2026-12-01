"""Public research stream, no trading access."""
import asyncio
import json
import time
from btc_v2_research.book_state import BookState

URL="wss://stream.bybit.com/v5/public/linear"
TOPIC="orderbook.50.BTCUSDT"

def liquidity_changes(before,after):
    common=before.keys() & after.keys()
    return {"reduced_common_level_btc":float(sum(max(0,before[p]-after[p]) for p in common)),
            "removed_level_btc":float(sum(before[p] for p in before.keys()-after.keys())),
            "added_level_btc":float(sum(after[p] for p in after.keys()-before.keys())),
            "increased_common_level_btc":float(sum(max(0,after[p]-before[p]) for p in common)),
            "interpretation":"displayed_changes_not_trade_or_cancel_attribution"}

async def run(emit):
    from websockets.asyncio.client import connect
    delay=1
    while True:
        book=BookState()
        try:
            async with connect(URL,open_timeout=10,ping_interval=15,ping_timeout=10,max_size=262144,max_queue=16) as ws:
                await ws.send(json.dumps({"op":"subscribe","args":[TOPIC]}))
                ack=json.loads(await asyncio.wait_for(ws.recv(),10))
                if ack.get("op")!="subscribe" or ack.get("success") is not True:
                    raise ValueError("subscription not confirmed")
                last_output=0
                while True:
                    message=json.loads(await asyncio.wait_for(ws.recv(),20))
                    old_bids,old_asks=book.bids.copy(),book.asks.copy()
                    metrics=book.apply(message)
                    if metrics is None:
                        continue
                    delay=1
                    now=time.monotonic()
                    if now-last_output>=15:
                        changes=None
                        if message["type"]=="delta":
                            changes={"bids":liquidity_changes(old_bids,book.bids),"asks":liquidity_changes(old_asks,book.asks)}
                        emit({"status":"observed","metrics":metrics,"last_update_changes":changes})
                        last_output=now
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            emit({"status":"resynchronizing","error":type(exc).__name__,"retry_seconds":delay})
            await asyncio.sleep(delay)
            delay=min(delay*2,60)

if __name__=="__main__":
    asyncio.run(run(lambda report:print(json.dumps(report,allow_nan=False),flush=True)))
