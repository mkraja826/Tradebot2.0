"""Context feeds remain observational until publication vintages can be verified."""
import json
import math
import re
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree
from datetime import datetime,timezone
from html.parser import HTMLParser
from statistics import correlation,StatisticsError
from zoneinfo import ZoneInfo

URLS={
    "world_news":"https://feeds.bbci.co.uk/news/world/rss.xml",
    "aggressive_flow":"https://fapi.binance.com/fapi/v1/klines?symbol=BTCUSDT&interval=1d&limit=5",
    "dxy":"https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?interval=1d&range=5d",
    "bls_calendar":"https://www.bls.gov/schedule/news_release/bls.ics",
    "etf_flow":"https://farside.co.uk/bitcoin-etf-flow-all-data/",
    "large_transfers":"https://mempool.space/api/mempool/recent",
    "geopolitics":"https://api.gdeltproject.org/api/v2/doc/doc?query=geopolitical%20risk&mode=artlist&maxrecords=5&format=json",
}

class Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows=[]
        self.row=[]
        self.cell=None
    def handle_starttag(self,tag,attrs):
        if tag=="tr":
            self.row=[]
        elif tag in ("td","th"):
            self.cell=[]
    def handle_data(self,text):
        if self.cell is not None:
            self.cell.append(text)
    def handle_endtag(self,tag):
        if tag in ("td","th") and self.cell is not None:
            self.row.append("".join(self.cell).strip())
            self.cell=None
        elif tag=="tr":
            self.rows.append(self.row)

def etf(raw,now):
    parser=Table()
    parser.feed(raw)
    dated={}
    header=[]
    for row in parser.rows:
        if row[:2]==["Date","IBIT"] and row[-1]=="Total":
            header=row
        elif header and len(row)==len(header) and re.fullmatch(r"\d{1,2} [A-Z][a-z]{2} \d{4}",row[0]):
            day=datetime.strptime(row[0],"%d %b %Y").date()
            if day<=now.date():
                dated[day]=row[1:]
    day=max(dated)
    cells=dated[day]
    total=cells[-1].replace(",","")
    if total.startswith("(") and total.endswith(")"):
        total="-"+total[1:-1]
    value=float(total)
    if not math.isfinite(value):
        raise ValueError("invalid flow")
    return {"date":day.isoformat(),"reported_net_usd_millions":value,"first_returned_date":str(min(dated)),
            "incomplete_fund_cells":sum(v in ("","-","–") for v in cells[:-1]),"publication_time_verified":False}

def decode(name,raw,now):
    if name=="etf_flow":
        return etf(raw,now)
    if name=="bls_calendar":
        future=[]
        for event in raw.split("BEGIN:VEVENT")[1:]:
            stamp=re.search(r"^DTSTART;TZID=US-Eastern:(\d{8}T\d{6})",event,re.M)
            label=re.search(r"^SUMMARY:(.+)",event,re.M)
            if stamp and label:
                t=datetime.strptime(stamp[1],"%Y%m%dT%H%M%S").replace(tzinfo=ZoneInfo("America/New_York"))
                if t>=now:
                    future.append((t.astimezone(timezone.utc).isoformat(),label[1].strip()))
        if not future:
            raise ValueError("no upcoming verified BLS events")
        return {"next_releases_utc":sorted(future)[:5]}
    if name=="world_news":
        rows=[]
        for item in ElementTree.fromstring(raw).findall("./channel/item")[:5]:
            stamp=parsedate_to_datetime(item.findtext("pubDate"))
            if stamp<=now:
                rows.append({"published":stamp.isoformat(),"link":item.findtext("link")})
        if not rows:
            raise ValueError("missing dated reports")
        return {"published_reports":rows,"scope":"world news; geopolitical impact unscored"}
    data=json.loads(raw)
    if name=="aggressive_flow":
        rows=sorted((r for r in data if r[6]<now.timestamp()*1000),key=lambda r:r[0])
        if len(rows)<2 or rows[-1][0]-rows[-2][0]!=86400000:
            raise ValueError("missing adjacent complete UTC bars")
        r=rows[-1]
        volume,buy,close,previous=map(float,(r[5],r[9],r[4],rows[-2][4]))
        if not (0<=buy<=volume and all(math.isfinite(v) and v>0 for v in (volume,close,previous))):
            raise ValueError("invalid taker data")
        delta=2*buy-volume
        return {"bar_start_utc":datetime.fromtimestamp(r[0]/1000,timezone.utc).isoformat(),
                "volume_delta_btc":delta,"price_change":close-previous,
                "cvd_divergence":None if delta==0 or close==previous else (delta>0)!=(close>previous),
                "scope":"Binance USD-M BTCUSDT one-day CVD change"}

    if name=="large_transfers":
        if not data or not all(re.fullmatch("[0-9a-f]{64}",r["txid"]) and isinstance(r["value"],int)
                               and r["value"]>=0 for r in data):
            raise ValueError("invalid mempool sample")
        return {"sample_count":len(data),"outputs_at_least_100_btc":sum(r["value"]>=10**10 for r in data),
                "coverage":"recent unconfirmed transactions, includes change; wallet ownership unknown"}
    if name=="geopolitics":
        return {"observed_headlines":[{"title":r["title"],"seen":r["seendate"]} for r in data["articles"][:5]]}
    row=data["chart"]["result"][0]
    if row["meta"]["symbol"]!="DX-Y.NYB":
        raise ValueError("index mismatch")
    pairs=[(t,float(v)) for t,v in zip(row["timestamp"],row["indicators"]["quote"][0]["close"],strict=True)
           if v is not None and math.isfinite(float(v)) and t<=now.timestamp()]
    stamp,close=max(pairs)
    return {"bar_start_utc":datetime.fromtimestamp(stamp,timezone.utc).isoformat(),"reported_close":close}

def equity_correlation(btc,equity,window=60):
    days=sorted(set(btc)&set(equity))[-(window+1):]
    if len(days)<window+1:
        return None
    def changes(series):
        return [math.log(series[b]/series[a]) for a,b in zip(days,days[1:])]
    try:
        return correlation(changes(btc),changes(equity))
    except StatisticsError:
        return None
