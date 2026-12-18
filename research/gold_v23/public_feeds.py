"""Public-only observations. No exchange credentials or order transport."""
import json, lzma, math, struct, time
from datetime import datetime, date, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from xml.etree import ElementTree as ET
from .macro_intelligence import Point, Move, MacroSnapshot, Event

WEIGHTS = {"EUR":.576, "JPY":.136, "GBP":.119, "CAD":.091, "SEK":.042, "CHF":.036}
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
TD = "https://api.twelvedata.com/time_series?"
CALENDAR = "https://xoomar.com/api/markets/calendar"
KINDS = {"cpi (":"cpi","nonfarm payrolls":"nfp","personal income and outlays (pce)":"pce",
         "fomc rate":"fomc_rate","fomc minutes":"fomc_minutes","retail sales":"retail_sales",
         "gross domestic product":"gdp","unemployment rate":"unemployment"}
UTC=timezone.utc

def fetch(url):
    headers={"User-Agent":"RecoverTradingGold/1.0.5"}
    if url.startswith("https://api.eulerpool.com/"):
        import os
        token=os.environ.get("EULERPOOL_API_KEY")
        if not token:raise ValueError("key_required")
        request=Request(url,headers=headers)
        request.add_unredirected_header("Authorization","Bearer "+token)
    else:request=Request(url,headers=headers)
    with urlopen(request,timeout=7) as f:
        if not f.geturl().startswith("https://"):raise ValueError("insecure_redirect")
        data=f.read(2000001)
    if not data or len(data)>2000000:raise ValueError("invalid_payload_length")
    return data

def number(x):
    if isinstance(x,bool) or not math.isfinite(float(x)):raise ValueError("invalid_number")
    return float(x)

def index(rates):
    """USD-base quotes. Invert USD per EUR and GBP before applying weights."""
    values={k:number(rates[k]) for k in WEIGHTS}
    if min(values.values())<=0:raise ValueError("bad_fx")
    return number(50.14348112*math.prod(v**WEIGHTS[k] for k,v in values.items()))

def fx(data,now):
    row=json.loads(data)
    if row["base"]!="USD" or type(row["timestamp"]) is not int or not 0<=now-row["timestamp"]<=7200:
        raise ValueError("invalid_fx_timestamp")
    return [[row["timestamp"],index(row["rates"])]]

def daily(data,now):
    row=json.loads(data)
    if row["base"]!="USD":raise ValueError("bad_base")
    today=datetime.fromtimestamp(now,UTC).date()
    points=sorted((d,index(v)) for d,v in row["rates"].items() if date.fromisoformat(d)<=today)
    if len(points)<2 or (today-date.fromisoformat(points[-1][0])).days>5:raise ValueError("stale_fx")
    return dict(date=points[-1][0],prior_date=points[-2][0],value=points[-1][1],
                change_pct=100*(points[-1][1]/points[-2][1]-1))

def treasury(data,now,real=False):
    cols=("TC_5YEAR","TC_10YEAR") if real else ("BC_2YEAR","BC_10YEAR")
    today=datetime.fromtimestamp(now,UTC).date()
    rows={}
    for el in ET.fromstring(data).findall(".//{*}properties"):
        row={x.tag.split("}")[-1]:x.text for x in el}
        day=date.fromisoformat(row["NEW_DATE"][:10])
        if day<=today and all(row.get(k) for k in cols):
            values={k:number(row[k]) for k in cols}
            if day in rows and values!=rows[day]:raise ValueError("conflicting_rates")
            rows[day]=values
    if not rows or (today-max(rows)).days>5:raise ValueError("stale_treasury")
    dates=sorted(rows)
    last=rows[dates[-1]]
    prev=rows[dates[-2]] if len(dates)>1 else {}
    return dict(date=max(rows).isoformat(),prior_date=dates[-2].isoformat() if prev else None,unit="percent",prior=prev,**last)

def bls(data,series):
    obj=json.loads(data)
    if obj["status"]!="REQUEST_SUCCEEDED":raise ValueError("bls_error")
    row,=obj["Results"]["series"]
    if row["seriesID"]!=series:raise ValueError("series_mismatch")
    values=sorted((v["year"]+"-"+v["period"][1:],number(v["value"])) for v in row["data"]
                  if v["value"] not in ("-",".","") and v["period"].startswith("M") and 1<=int(v["period"][1:])<=12)
    months=[int(t[:4])*12+int(t[-2:]) for t,_ in values[-2:]]
    if len(months)!=2 or months[1]-months[0]!=1:raise ValueError("missing_latest_period")
    return dict(period=values[-1][0],value=values[-1][1],previous=values[-2][1],series=series,
                unit="index" if series.startswith("CU") else "thousand_jobs")

def fed(data,now):
    items=[]
    for el in ET.fromstring(data).findall(".//item"):
        title=el.findtext("title","")
        if "fomc" not in title.lower() and "federal open market committee" not in title.lower():continue
        at=int(parsedate_to_datetime(el.findtext("pubDate")).timestamp())
        if at<=now:items.append((at,title[:150]))
    if not items:raise ValueError("no_fomc")
    when,title=max(items)
    return dict(published_at=when,title=title)

def calendar(data,now,prior):
    rows=json.loads(data)
    if isinstance(rows,dict):rows=rows["data"]
    existing={x["id"]:x for x in prior}
    out={}
    for row in rows:
        label=str(row.get("eventName") or row.get("event") or row.get("name","")).lower()
        kind=next((v for k,v in KINDS.items() if label.startswith(k)),None)
        if not kind or row.get("country","US") not in ("US","USA","United States"):continue
        value=row.get("scheduledAt") or row.get("datetime")
        if not value:continue
        t=datetime.fromisoformat(value.replace("Z","+00:00"))
        if t.tzinfo is None:continue
        at=int(t.timestamp())
        if not now-172800<=at<=now+45*86400:continue
        key=f"{kind}/{at}"
        old=existing.get(key,{})
        def field(name):
            v=row.get(name)
            try:return None if v is None else number(v)
            except (TypeError,ValueError):return None
        actual=field("actual") if now>=at else None
        forecast=field("forecast") if row.get("forecast") is not None else field("consensus")
        unit=str(row.get("unit") or "")[:50]
        if old.get("unit")!=unit:old={}
        if now>=at:forecast=old.get("consensus")
        record=dict(id=key,kind=kind,at=at,known=old.get("known",now),unit=unit,
                    previous=field("previous"),actual=actual,consensus=forecast,
                    consensus_at=(now if now<at and forecast is not None else old.get("consensus_at")),
                    actual_at=(old.get("actual_at") if old.get("actual")==actual else now) if actual is not None else None)
        if key in out and out[key]!=record:raise ValueError("ambiguous_event")
        out[key]=record
    if not out:raise ValueError("empty_calendar")
    return sorted(out.values(),key=lambda e:e["at"])[:60]

def duka(read,now):
    # Last tick of a fully completed UTC hour, BID side, never the live spot.
    end=now//3600*3600
    dt=datetime.fromtimestamp(end-3600,UTC)
    rates={}
    for k in WEIGHTS:
        inverted=k in ("EUR","GBP")
        pair=k+"USD" if inverted else "USD"+k
        url=f"https://datafeed.dukascopy.com/datafeed/{pair}/{dt.year}/{dt.month-1:02}/{dt.day:02}/{dt.hour:02}h_ticks.bi5"
        decoder=lzma.LZMADecompressor(memlimit=64000000)
        buf=decoder.decompress(read(url),max_length=6000000)
        if not decoder.eof or decoder.unused_data or not buf or len(buf)%20:raise ValueError("partial_ticks")
        ms,ask,bid=struct.unpack_from(">III",buf,len(buf)-20)
        if not 3540000<=ms<3600000 or not 0<bid<=ask:raise ValueError("invalid_last_tick")
        price=bid/(1000 if k=="JPY" else 100000)
        rates[k]=1/price if inverted else price
    return [[end,index(rates)]]

def twelve(read,symbol,now,key):
    url=TD+f"symbol={symbol}&interval=1h&outputsize=4&timezone=UTC&apikey="+key
    row=json.loads(read(url))
    if row.get("code")==429:raise ValueError("quota")
    meta=row["meta"]
    if meta["symbol"]!=symbol or meta["interval"]!="1h":raise ValueError("wrong_instrument")
    points={}
    for item in row["values"]:
        end=int(datetime.strptime(item["datetime"],"%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC).timestamp())+3600
        if end>now:continue
        if end in points or number(item["close"])<=0:raise ValueError("ambiguous_bar")
        points[end]=number(item["close"])
    stamps=sorted(points)
    if len(stamps)<2 or stamps[-1]-stamps[-2]!=3600 or now-stamps[-1]>3600:
        raise ValueError("stale_bars")
    return dict(close_at=stamps[-1],price=points[stamps[-1]],
                hourly_pct=100*(points[stamps[-1]]/points[stamps[-2]]-1))

def fresh_move(history,now,source):
    valid=[p for p in history if len(p)==3 and 0<p[0]<=p[2]<=now and number(p[1])>0]
    if len(valid)<2:return None
    a,b=valid[-2:]
    if b[0]-a[0]!=3600 or now-b[0]>1800:return None
    return Move(Point(a[1],a[0],a[2]),Point(b[1],b[0],b[2]),source+"_six_pair_proxy")

class Feeds:
    """One background owner. Bound requests by provider and persist retry state."""
    def __init__(self,source,reader=fetch,clock=time.time,td_key=None):
        self.source=source
        self.read=reader
        self.clock=clock
        self.td_key=td_key
        self.data=dict(source.refs.get("v105",{}))
        self.data.pop("status",None)

    def request(self,provider,url):
        now=int(self.clock())
        budgets=self.data.setdefault("budgets",{})
        # No credentials are persisted. Failure consumes a request too.
        daily_limit={"bls":20,"twelve":640,"duka":144,"xoomar":288}.get(provider,144)
        record=budgets.get(provider,{})
        day=now//86400
        used=record.get("used",0) if record.get("day")==day else 0
        recent=[t for t in record.get("recent",[]) if now-t<60]
        if used>=daily_limit or len(recent)>=8 or now<record.get("blocked",0):raise ValueError("quota")
        budgets[provider]=dict(day=day,used=used+1,recent=recent+[now])
        try:return self.read(url)
        except HTTPError as exc:
            if exc.code==429:
                delay=(exc.headers or {}).get("Retry-After","900")
                budgets[provider]["blocked"]=now+max(60,int(delay) if delay.isdecimal() else 900)
            raise

    def poll(self,key,interval,fn):
        now=int(self.clock())
        old=self.data.get(key,{})
        if now<old.get("retry",0):return
        try:
            value=fn()
            at=int(self.clock())
            if key in ("fx_hour","duka"):
                series={p[0]:p for p in old.get("value",[])}
                for ts,v in value:
                    if ts in series and series[ts][1]!=v:raise ValueError("revised_fx")
                    series.setdefault(ts,[ts,v,at])
                value=sorted(series.values())[-26:]
            self.data[key]=dict(value=value,observed=at,retry=at+interval,errors=0)
        except Exception as exc:
            failures=min(8,old.get("errors",0)+1)
            code=getattr(exc,"code",None)
            reason=("HTTP_"+str(code)) if code else "quota" if str(exc)=="quota" else type(exc).__name__
            delay=21600 if code in (401,403) else min(3600,120*2**(failures-1))
            self.data[key]=dict(old,errors=failures,error=reason,retry=now+delay)

    def refresh(self):
        now=int(self.clock())
        day=datetime.fromtimestamp(now,UTC).date()
        read=self.request
        self.poll("fx_hour",600,lambda:fx(read("fx","https://api.exchangerate.fun/latest?base=USD"),int(self.clock())))
        if not fresh_move(self.data.get("fx_hour",{}).get("value",[]),now,"exchange"):
            self.poll("duka",3600,lambda:duka(lambda url:read("duka",url),now))
        self.poll("fx_day",14400,lambda:daily(read("frankfurter",
            f"https://api.frankfurter.dev/v1/{day-timedelta(days=10)}..{day}?base=USD&symbols=EUR,JPY,GBP,CAD,SEK,CHF"),now))
        for real,key in ((False,"nominal"),(True,"real")):
            def rates():
                for month in (day,day.replace(day=1)-timedelta(days=1)):
                    feed="daily_treasury_"+("real_" if real else "")+"yield_curve"
                    raw=read("treasury",TREASURY+f"?data={feed}&field_tdr_date_value_month={month:%Y%m}")
                    try:return treasury(raw,now,real)
                    except ValueError:
                        if day.day>5:raise
                raise ValueError("no_recent_yield")
            self.poll(key,14400,rates)
        import os
        if os.environ.get("EULERPOOL_API_KEY"):
            def primary():
                raw=read("eulerpool","https://api.eulerpool.com/api/1/calendar/economic-calendar?days=30&limit=100")
                return calendar(raw,int(self.clock()),self.data.get("eulerpool",{}).get("value",[]))
            self.poll("eulerpool",3600,primary)
        def events():
            prior=self.data.get("calendar",{}).get("value",[])
            return calendar(read("xoomar",CALENDAR+f"?from={day-timedelta(days=1)}&to={day+timedelta(days=40)}&importance=high"),
                            int(self.clock()),prior)
        self.poll("calendar",360,events)
        for key,series in (("cpi","CUSR0000SA0"),("payrolls","CES0000000001")):
            self.poll(key,14400,lambda:bls(read("bls","https://api.bls.gov/publicAPI/v1/timeseries/data/"+series),series))
        self.poll("fomc",1800,lambda:fed(read("fed","https://www.federalreserve.gov/feeds/press_monetary.xml"),now))
        if self.td_key:
            for symbol in ("SHY","IEF"):
                self.poll(symbol,1800,lambda:twelve(lambda url:read("twelve",url),symbol,now,self.td_key))
        self.source.refresh(lambda:{"v105":json.loads(json.dumps(dict(self.data,status="ready"),allow_nan=False))})
        self.source.failed=tuple(k for k,v in self.data.items() if v.get("error"))

SOURCES={"eulerpool":"Eulerpool","calendar":"XOOMAR","fx_day":"Frankfurter daily proxy","fx_hour":"ExchangeRate.fun proxy",
         "duka":"Dukascopy BID proxy","nominal":"US Treasury nominal","real":"US Treasury real",
         "cpi":"BLS CPI","payrolls":"BLS payrolls","fomc":"Federal Reserve",
         "SHY":"Twelve Data short bond ETF price proxy","IEF":"Twelve Data intermediate bond ETF price proxy"}

def snapshot(data,now,bias=None):
    details={}
    move=None
    events=[]
    for key,source in SOURCES.items():
        row=data.get(key,{})
        age=now-row.get("observed",0)
        state=dict(source=source,available_at=row.get("observed"),retry_at=row.get("retry"),
                   error=row.get("error"),fresh=False)
        details[key]=state
        if not row and key in ("SHY","IEF","eulerpool"):state["error"]="key_required"
        if "value" not in row or age<0:continue
        value=row["value"]
        if key in ("fx_hour","duka"):
            m=fresh_move(value,now,source)
            state.update(observed_at=value[-1][0],fresh=m is not None)
            if m:
                state["hourly_pct"]=100*(m.current.value/m.prior.value-1)
                if move is None:move=m
        elif key in ("calendar","eulerpool"):
            if age>(4200 if key=="eulerpool" else 1800):continue
            state["events"]=[e for e in value if now-3600<e["at"]<=now+86400*7][:8]
            have=False
            for e in value:
                if e["known"]<=min(now,e["at"]) and now-3600<e["at"]<=now+86400*7:
                    have=True
                    if any(event.event_id==e["id"] for event in events):continue
                    events.append(Event(e["id"],e["kind"],e["at"],e["known"],actual=e["actual"],
                        actual_available_at=e["actual_at"],consensus=e["consensus"],consensus_available_at=e["consensus_at"]))
            state["fresh"]=have
        elif key in ("SHY","IEF"):
            if 0<=now-value["close_at"]<=1800:state.update(fresh=True,observation=value)
        elif age<=22200:
            if key in ("nominal","real","fx_day") and not 0<=(datetime.fromtimestamp(now,UTC).date()-date.fromisoformat(value["date"])).days<=5:continue
            if key in ("cpi","payrolls") and not 0<=(datetime.fromtimestamp(now,UTC).date()-date.fromisoformat(value["period"]+"-01")).days<=75:continue
            if key=="fomc" and not 0<=now-value["published_at"]<=70*86400:continue
            state.update(fresh=True,observation=value)
    if details["fx_day"]["fresh"] and details["nominal"]["fresh"]:
        dx=details["fx_day"]["observation"]
        y=details["nominal"]["observation"]
        if y["date"]==dx["date"] and y["prior_date"]==dx["prior_date"] and "BC_10YEAR" in y["prior"]:
            change=y["BC_10YEAR"]-y["prior"]["BC_10YEAR"]
            if change*dx["change_pct"]>0:bias=-1 if change>0 else 1
    return MacroSnapshot(now,dxy=move,events=tuple(events) or None,daily_bias=bias),details
