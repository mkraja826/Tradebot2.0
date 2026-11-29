"""Normalize Bybit allLiquidation events; transport not included."""
from btc_v2_research.derivatives import number

TOPIC="allLiquidation.BTCUSDT"
WS_URL="wss://stream.bybit.com/v5/public/linear"

def normalize(message):
    if message.get("topic")!=TOPIC:
        return []
    events=[]
    for row in message.get("data",[]):
        if row.get("s")!="BTCUSDT" or row.get("S") not in ("Buy","Sell"):
            continue
        timestamp=number(row.get("T"),True)
        size=number(row.get("v"),True)
        price=number(row.get("p"),True)
        if None in (timestamp,size,price):
            continue
        events.append({"provider":"bybit","symbol":"BTCUSDT","event_timestamp_ms":timestamp,
                       "reported_side":row["S"],"size_btc":size,"bankruptcy_price":price,
                       "estimated_notional_usdt":size*price})
    return events
