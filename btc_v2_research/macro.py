"""Daily macro observations; never treat publication dates as intraday timestamps."""
import csv
import io
import math
from datetime import date
from urllib.request import Request,build_opener,HTTPRedirectHandler
from concurrent.futures import ThreadPoolExecutor

SERIES={"broad_dollar":"DTWEXBGS","treasury_10y":"DGS10","real_yield_10y":"DFII10","fed_effective_rate":"DFF","sp500":"SP500","vix":"VIXCLS"}
SERIES.update(fed_assets="WALCL", cpi="CPIAUCSL", producer_prices="PPIACO",
              pce_prices="PCEPI", payrolls="PAYEMS", unemployment="UNRATE")
FREQUENCY = {"WALCL": "weekly", **dict.fromkeys(
    ("CPIAUCSL", "PPIACO", "PCEPI", "PAYEMS", "UNRATE"), "monthly")}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None

def parse(raw,series,today):
    rows=[]
    for row in csv.DictReader(io.StringIO(raw)):
        try:
            day=date.fromisoformat(row["observation_date"])
            value=float(row[series])
            if day<=today and math.isfinite(value):
                rows.append((day,value))
        except (ValueError,KeyError,TypeError):
            continue
    rows=sorted(dict(rows).items())
    if not rows:
        raise ValueError("no valid observations")
    day,value=rows[-1]
    return {"observation_date":day.isoformat(),"value":value,"previous_value":rows[-2][1] if len(rows)>1 else None,
            "calendar_age_days":(today-day).days,"publication_time_verified":False,"frequency":FREQUENCY.get(series,"daily")}

def fetch(series):
    url="https://fred.stlouisfed.org/graph/fredgraph.csv?id="+series
    with build_opener(NoRedirect()).open(Request(url,headers={"User-Agent":"RecoverResearch/1.0"}),timeout=10) as response:
        raw=response.read(2097153)
    if len(raw)>2097152:
        raise ValueError("response too large")
    return raw.decode("utf-8-sig")

def collect(fetcher=fetch,today=None):
    today=today or date.today()
    def one(item):
        name,series=item
        try:
            return name,{"status":"observed","series":series,**parse(fetcher(series),series,today)}
        except Exception as exc:
            return name,{"status":"failed","series":series,"error":type(exc).__name__}
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(pool.map(one,SERIES.items()))
