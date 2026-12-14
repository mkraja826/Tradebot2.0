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
                        rid=integer(row["id"])
                        if rid<=0 or rid in ids:raise ValueError("duplicate_funding_row")
                        ids.add(rid)
                        at=stamp(row["created_at"])
                        if (row["transaction_type"]!="funding" or integer(row["asset_id"])!=asset
                            or row["asset_symbol"]!="USD" or not seed.anchor<=at<=now):raise ValueError("invalid_funding_row")
                        if integer(row["product_id"])==s.product_id:total-=dec(row["amount"])
                    cursor=page["meta"].get("after")
                    if cursor is None or cursor=="":complete=True;break
                    if not isinstance(cursor,str) or cursor in seen:raise ValueError("invalid_funding_cursor")
                    seen.add(cursor)
                last=[r for r in b.wallet()["result"] if r.get("asset_symbol")=="USD"]
                if len(last)!=1 or str(last[0].get("user_id"))!=s.account_id or not complete:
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
        return out
