"""BTC V2 public-data supervisor. No credentials, account or order client."""
import argparse
import asyncio
import json
import time
from pathlib import Path
from btc_v2_research import book_stream,trade_stream,liquidation_stream,evidence,daily,delta_stream
from btc_v2_research.qa import Journal,health
from btc_v2_research.runner import cycle
from btc_v2_research.storage import ResearchStore

def snapshot(path):
    store=ResearchStore(path)
    try:
        return cycle(store,path)
    finally:
        store.close()

async def run(path):
    journal=Journal(path)
    last={}
    def emit(source,row):
        now=time.monotonic()
        status=row.get("status")
        if status=="message_received" and now-last.get(source,0)<15:
            return
        journal.write(source,row)
        last[source]=now
    async def periodic(source,interval,fn):
        while True:
            try:
                result=await asyncio.to_thread(fn)
                if source=="context":
                    for row in result:
                        emit("source/"+row["source"],row)
                    result={"status":"complete" if all(r["status"]=="observed" for r in result) else "degraded"}
                elif snap:=result.pop("snapshot",None):
                    result["coverage"]={k:snap[k] for k in ("expected_count","recent_count","schema_valid_count")}
                emit(source,result)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                emit(source,{"status":"failed","error":type(exc).__name__})
            await asyncio.sleep(interval)
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(periodic("market",15,lambda:snapshot(path)))
            group.create_task(periodic("context",6*3600,evidence.audit))
            group.create_task(periodic("decision",6*3600,daily.collect))
            group.create_task(delta_stream.run(lambda r:emit("delta/"+r.get("channel","connection"),r)))
            for name,module in (("book",book_stream),("flow",trade_stream),("liquidations",liquidation_stream)):
                group.create_task(module.run(lambda row,n=name:emit(n,row)))
    finally:
        journal.close()

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=("collect","health"))
    p.add_argument("--directory",type=Path,required=True)
    args=p.parse_args()
    if args.command=="collect":
        asyncio.run(run(args.directory))
    else:
        status=health(args.directory)
        print(json.dumps(status,allow_nan=False))
        raise SystemExit(0 if status["status"]=="healthy" else 1)
