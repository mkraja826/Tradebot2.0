"""Latest closed-day public-market research decision; never sends an order."""
import csv
import io
import json
from datetime import datetime,timedelta,timezone,date
from tempfile import TemporaryDirectory
from pathlib import Path
from btc_v2_research import history,macro,evidence
from btc_v2_research.context_sources import equity_correlation
from btc_v2_research.strategy import decide
from btc_v2_research.technicals import features,disagreement

def collect():
    end=datetime.now(timezone.utc).date()-timedelta(days=1)
    with TemporaryDirectory() as temp:
        path=Path(temp)/"public.json"
        digest=history.download(date(2023,12,29),end,path)
        data=history.unpack(json.loads(path.read_bytes()))
    bars=history.candles(data["trade"])
    if len(bars)<200 or bars[-1].day!=end:
        raise ValueError("missing latest closed candle or warmup")
    f=features(bars)[-1]
    today,previous=bars[-1],bars[-2]
    oi=data["oi"]
    if today.day in oi and previous.day in oi:
        f["oi_divergence"]=disagreement(today.close-previous.close,oi[today.day]["close"]-oi[previous.day]["close"])
    flow=evidence.inspect("aggressive_flow")
    observation=flow.get("observation",{})
    if observation.get("bar_start_utc","")[:10]==str(end):
        f["cvd_divergence"]=observation["cvd_divergence"]
    try:
        equity={date.fromisoformat(r["observation_date"]):float(r["SP500"])
                for r in csv.DictReader(io.StringIO(macro.fetch("SP500"))) if r["SP500"] not in ("",".")}
        corr=equity_correlation({b.day:b.close for b in bars},equity)
    except (OSError,ValueError,KeyError):
        corr=None
    return {"status":"observed","decision_day":str(end),"input_sha256":digest,"features":f,
            "equity_return_correlation_60_common_dates":corr,"signal":decide(today,f),
            "flow_source":flow["status"],"account":"none","intended_demo_symbol":"BTCUSD"}

if __name__=="__main__":
    print(json.dumps(collect(),allow_nan=False))
