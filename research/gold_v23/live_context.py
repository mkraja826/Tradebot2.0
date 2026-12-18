"""Read-only costs and funding using the existing authenticated demo client.

Funding sign follows wallet cash flow: a positive venue credit is negative cost.
Missing, incomplete or conflicting settlement evidence stays unknown. Estimates
and actual fill commissions are never conflated. Macro sources are injected from
existing infrastructure; published daily observations are not relabelled hourly.
"""
import time
from .broker_observation import integer,number,dec,stamp,FundingEvidence,warn
from .live_market import LiveMarket
from .macro_intelligence import MacroSnapshot,evaluate

class Context:
    def __init__(self,market,*,macro_source=None,clock=time.time):
        if not isinstance(market,LiveMarket):raise ValueError("existing_demo_market_required")
        if macro_source is not None and not callable(macro_source):raise ValueError("existing_macro_source_required")
        self.market=market;self.macro_source=macro_source;self.clock=clock
    def collect(self,seed=None):
        now=int(self.clock());s=self.market.scope;b=self.market.broker;self.market._check()
        out=dict(funding=None,funding_paid=None,exit_fee_rate=None,macro=None,warnings=[])
        try:
            p=b.product(s.symbol)
            if p.get("symbol")!=s.symbol or p.get("id")!=s.product_id:raise ValueError("wrong_product")
            rate=number(p["taker_commission_rate"])
            if not 0<=rate<1:raise ValueError("invalid_fee_rate")
            out["exit_fee_rate"]=rate
            out["warnings"].append(warn("exit_fee_estimate_excludes_unverified_tax_or_discounts"))
        except Exception:out["warnings"].append(warn("fee_schedule_unavailable"))
        if seed is not None:
            try:
                first=[r for r in b.wallet()["result"] if r.get("asset_symbol")=="USD"]
                if len(first)!=1 or str(first[0].get("user_id"))!=s.account_id:raise ValueError("wallet_owner_mismatch")
                asset=integer(first[0]["asset_id"])
                cursor=None;seen=set();ids=set();total=dec(0);complete=False
                for _ in range(20):
                    params=dict(asset_ids=str(asset),start_time=seed.anchor*1000000,end_time=now*1000000,
                        transaction_types="funding",page_size=100)
                    if cursor:params["after"]=cursor
                    page=b._request("GET","/v2/wallet/transactions",params=params,auth=True,envelope=True)
                    if not isinstance(page["result"],list) or not isinstance(page["meta"],dict):raise ValueError("invalid_funding_page")
                    for row in page["result"]:
                        from .accounting_worker import funding_identity
                        rid=funding_identity(row)
                        if rid in ids:raise ValueError("duplicate_funding_row")
                        ids.add(rid)
                        at=stamp(row["created_at"])
                        if (row["transaction_type"]!="funding" or integer(row["asset_id"])!=asset
                            or row["asset_symbol"]!="USD" or row.get("user_id") is not None and str(row["user_id"])!=s.account_id
                            or not seed.anchor<=at<=now):raise ValueError("invalid_funding_row")
                        if integer(row["product_id"])==s.product_id:total-=dec(row["amount"])
                    cursor=page["meta"].get("after")
                    if cursor is None or cursor=="":complete=True;break
                    if not isinstance(cursor,str) or cursor in seen:raise ValueError("invalid_funding_cursor")
                    seen.add(cursor)
                last=[r for r in b.wallet()["result"] if r.get("asset_symbol")=="USD"]
                if len(last)!=1 or str(last[0].get("user_id"))!=s.account_id or integer(last[0]["asset_id"])!=asset or not complete:
                    raise ValueError("funding_scope_or_coverage_unverified")
                out["funding"]=FundingEvidence(s,seed.client_id,number(total),now,True,"authenticated_demo_wallet_transactions_as_observed")
                out["funding_paid"]=number(total)
                out["warnings"].append(warn("funding_as_observed_late_settlements_may_arrive"))
            except Exception:out["warnings"].append(warn("funding_settlement_unavailable"))
        try:
            macro=self.macro_source(now) if self.macro_source else None
            if not isinstance(macro,MacroSnapshot) or macro.as_of!=now:raise ValueError("macro_source_unavailable")
            out["macro"]=macro
        except Exception:out["warnings"].append(warn("macro_source_unavailable"))
        out["macro_context"]=evaluate(out["macro"],as_of=now).__dict__
        if isinstance(self.macro_source,PublishedContext):
            try:
                out["macro_context"]["published"]=self.macro_source.view(now)
                out["macro_context"]["daily_bias"]=getattr(out["macro"],"daily_bias",None)
                if self.macro_source.failed:out["warnings"].append(warn("published_source_retry"))
                providers=out["macro_context"]["published"].get("providers",{})
                if not any(providers.get(k,{}).get("fresh") for k in ("nominal","real","fx_day")) and not any(out["macro_context"]["published"].get(k) for k in ("DTWEXBGS","DGS2","DGS10","DFII10")):
                    out["warnings"].append(warn("published_daily_stale_or_missing"))
            except Exception:
                out["warnings"].append(warn("published_context_unavailable"))
        return out


def collect_published(*,reader=None):
    """Supplement the packaged feed with DGS2 and official BLS metadata."""
    import csv,io
    from datetime import datetime,timezone,timedelta,date
    from math import isfinite
    from recover_trading import macro_feed as feed
    from tradebot.news_context_v3 import URLS,parse
    read=reader or feed.fetch
    refs=feed.collect_context(reader=read)
    result={k:refs[k] for k in ("broad_dollar","yields","fomc_release") if k in refs}
    for key in ("short_yield","cpi_release","nfp_release"):
        try:
            if key=="short_yield":
                begin=datetime.now(timezone.utc).date()-timedelta(days=45)
                raw=read(feed.FRED+"DGS2&cosd="+begin.isoformat())
                now=datetime.now(timezone.utc)
                data={}
                for row in csv.DictReader(io.StringIO(raw)):
                    day=date.fromisoformat(row["observation_date"])
                    if day>=now.date() or row["DGS2"] in (".",""):continue
                    value=float(row["DGS2"])
                    if not isfinite(value) or day in data and data[day]!=value:raise ValueError("invalid_daily")
                    data[day]=value
                if not data:raise ValueError("missing_daily")
                series=[dict(date=d.isoformat(),value=data[d]) for d in sorted(data)[-6:]]
                item=dict(macro_history=dict(source="fred_daily_as_observed",series={"DGS2":series}))
            else:
                raw=read(URLS[key]);now=datetime.now(timezone.utc)
                item=dict(data=parse(raw,key,now))
            result[key]=dict(status="ready",observed_at=now.timestamp(),**item)
        except Exception:result[key]=dict(status="unavailable")
    return result


class PublishedContext:
    """Atomic cache of public observations. No HTTP or disk I/O on the scan path."""
    def __init__(self,path):
        import json
        self.path=path
        self.refs={}
        self.failed=()
        try:
            if path.stat().st_size<=65536:
                refs=json.loads(path.read_text())
                if isinstance(refs,dict):self.refs=refs
        except (OSError,ValueError):pass

    def refresh(self,collect):
        import json,os,tempfile
        incoming=collect()
        self.failed=tuple(k for k,v in incoming.items() if v.get("status")!="ready")
        self.refs={**self.refs,**{k:v for k,v in incoming.items() if v.get("status")=="ready"}}
        data=json.dumps(self.refs,allow_nan=False)
        if len(data)>65536:raise ValueError("oversize_public_context")
        with tempfile.NamedTemporaryFile(dir=self.path.parent,mode="w",delete=False) as tmp:
            tmp.write(data)
        try:os.replace(tmp.name,self.path)
        finally:
            if os.path.exists(tmp.name):os.unlink(tmp.name)

    def run(self,stop):
        import os
        from .public_feeds import Feeds
        feeds=Feeds(self,td_key=os.environ.get("TWELVE_DATA_API_KEY"))
        while not stop.is_set():
            try:
                feeds.refresh()
            except Exception:self.failed=("refresh",)
            if stop.wait(60):break

    def __call__(self,now):
        # Releases observed after publication cannot establish an ex ante calendar.
        # A daily move is not an hourly surprise. Only use a common direction
        # across two or more dated series as the final tie-breaker.
        view=self.view(now)
        votes=[v["gold_bias"] for v in view.values() if isinstance(v,dict) and v.get("gold_bias") is not None]
        bias=votes[0] if len(votes)>=2 and len(set(votes))==1 else None
        if "v105" in self.refs:
            from .public_feeds import snapshot
            return snapshot(self.refs["v105"],now,bias)[0]
        return MacroSnapshot(now,daily_bias=bias)

    def view(self,now):
        from datetime import date,datetime,timezone
        from math import isfinite
        refs=self.refs
        today=datetime.fromtimestamp(now,timezone.utc).date()
        result=dict(dxy=None,pce_release=None,calendar=None,source_errors=self.failed)
        for key,code in (("broad_dollar","DTWEXBGS"),("short_yield","DGS2"),
                         ("yields","DGS10"),("yields","DFII10"),
                         ("fomc_release",None),("cpi_release",None),("nfp_release",None)):
            name=code or key
            result[name]=None
            try:
                row=refs[key];at=row["observed_at"]
                if row["status"]!="ready" or not 0<=now-at<=22200:continue
                if code:
                    hist=row["macro_history"];series=hist["series"][code]
                    days=[date.fromisoformat(x["date"]) for x in series]
                    values=[x["value"] for x in series]
                    if (hist["source"] not in ("fred_daily_as_observed","alfred_same_day_vintage_as_observed")
                        or days!=sorted(set(days)) or not 1<=(today-days[-1]).days<=(8 if code=="DTWEXBGS" else 5)
                        or not all(type(x) in (float,int) and isfinite(x) for x in values)
                        or code=="DTWEXBGS" and min(values)<=0):continue
                    result[name]=dict(frequency="daily",observation_date=days[-1].isoformat(),
                        available_at=at,age_seconds=now-at,value=values[-1],source=hist["source"],
                        gold_bias=((values[-1]<values[0])-(values[-1]>values[0]))
                            if len(values)==6 and (days[-1]-days[0]).days<=12 else None)
                else:
                    item=row["data"]
                    when=datetime.fromisoformat(item.get("published_at") or item["feed_timestamp"])
                    if when.tzinfo is None or when.timestamp()>at:continue
                    result[name]=dict(feed_timestamp=when.timestamp(),available_at=at,
                        release_time_verified=key=="fomc_release",source=item["source"])
            except (IndexError,TypeError,ValueError,KeyError,AttributeError,OverflowError):continue
        if "v105" in refs:
            from .public_feeds import snapshot
            result["providers"]=snapshot(refs["v105"],now)[1]
        return result
