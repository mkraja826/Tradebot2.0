"""Compare frozen candidates on identical independent public inputs."""
import argparse
import hashlib
import json
from pathlib import Path
from btc_v2_research.intraday_history import validate,RESOLUTIONS
from btc_v2_research.intraday_replay import simulate,CANDIDATES,EXPERIMENTS

def study(paths,start,end):
    inputs={}
    hashes={}
    for resolution,path in zip(("5m","15m","1h"),paths):
        raw=Path(path).read_bytes()
        doc=json.loads(raw)
        if doc["resolution"]!=resolution or doc["source"]!="Delta India public candles":
            raise ValueError("wrong input provenance or resolution")
        step=RESOLUTIONS[resolution]
        inputs[resolution]={k:validate(doc["data"][k],doc["start"],doc["end_exclusive"],step) for k in ("trade","mark")}
        hashes[resolution]=hashlib.sha256(raw).hexdigest()
    if start%300 or end%300 or start>=end:
        raise ValueError("invalid evaluation window")
    for resolution,data in inputs.items():
        if data["trade"][0]["time"]>start-60*3600 or data["trade"][-1]["time"]+RESOLUTIONS[resolution]<end:
            raise ValueError("insufficient warmup or coverage")
    a,b,c=(inputs[k]["trade"] for k in ("5m","15m","1h"))
    results={}
    for candidate in CANDIDATES+EXPERIMENTS:
        metrics,trades=simulate(a,b,c,inputs["5m"]["mark"],candidate,start,end)
        results[candidate]={"metrics":metrics,"trades":trades}
    return {"mode":"research_only","start":start,"end_exclusive":end,"input_sha256":hashes,"results":results}

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("five")
    p.add_argument("fifteen")
    p.add_argument("hour")
    p.add_argument("start",type=int)
    p.add_argument("end",type=int)
    a=p.parse_args()
    print(json.dumps(study((a.five,a.fifteen,a.hour),a.start,a.end),allow_nan=False,indent=2))
