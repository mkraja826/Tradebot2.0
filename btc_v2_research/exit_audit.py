"""Independent exit ordering check. Downloads only public one-minute candles on exit days."""
import json
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

def minute_rows(symbol,start):
    url="https://api.india.delta.exchange/v2/history/candles?"+urlencode(
        dict(symbol=symbol,start=start,end=start+86399,resolution="1m"))
    with urlopen(url,timeout=30) as response:
        raw=response.read(1_000_001)
    if len(raw)>1_000_000:
        raise ValueError("response too large")
    doc=json.loads(raw)
    if not doc["success"]:
        raise ValueError("provider failure")
    rows={r["time"]:r for r in doc["result"]}
    if len(rows)!=len(doc["result"]) or set(rows)!=set(range(start,start+86400,60)):
        raise ValueError("incomplete minute coverage")
    return rows

def analyze(journal,fetch=minute_rows):
    out=[]
    side=None
    for line in journal:
        event=json.loads(line)
        if "opened" in event:
            side=event["opened"]["side"]
        if "closed" not in event:
            continue
        day=event["day"]
        result={"day":day,"daily_exit":event["closed"]["exit"]}
        try:
            start=int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())
            trade,mark=[fetch(sym,start) for sym in ("BTCUSD","MARK:BTCUSD")]
            stop,target,liq=[event[k] for k in ("stop","target","liquidation_mark")]
            for stamp,b in sorted(trade.items()):
                m=mark[stamp]
                hits=[]
                if (m["low"]<=liq if side==1 else m["high"]>=liq):
                    hits.append("liquidation")
                if (b["low"]<=stop if side==1 else b["high"]>=stop):
                    hits.append("stop")
                if (b["high"]>=target if side==1 else b["low"]<=target):
                    hits.append("target")
                if hits:
                    result.update(first_minute_utc=datetime.fromtimestamp(stamp,timezone.utc).isoformat(),
                                  candidates=hits,status="resolved" if len(hits)==1 else "ambiguous")
                    break
            else:
                result["status"]="no_threshold_crossing"
        except (OSError,ValueError,KeyError,TypeError) as exc:
            result.update(status="unavailable",error=str(exc))
        out.append(result)
    return out

if __name__=="__main__":
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("journal",type=Path)
    with p.parse_args().journal.open() as fp:
        print(json.dumps(analyze(fp),indent=2))
