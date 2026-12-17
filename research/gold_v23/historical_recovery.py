"""Read-only recovery of one closed trade from its durable journal evidence."""
from dataclasses import replace
import time
from math import isfinite
from . import broker_observation as bo
from .execution_contract import Scope, equal, ident

class QueryBudget:
    """Bound total requests, including history fallback pages."""
    def __init__(self, *, max_requests=48, max_seconds=30, clock=time.monotonic):
        if type(max_requests) is not int or not 1<=max_requests<=48 or not 0<max_seconds<=30:
            raise ValueError("invalid_history_budget")
        self.remaining=max_requests
        self.clock=clock
        self.deadline=clock()+max_seconds

    def check(self):
        if self.clock()>=self.deadline:
            raise ValueError("historical_deadline_exceeded")

    def call(self, fn, *args, **kwargs):
        self.check()
        if self.remaining<=0:
            raise ValueError("historical_request_budget_exhausted")
        self.remaining-=1
        from recover_trading.broker import BrokerError
        try:
            result=fn(*args,**kwargs)
        except TimeoutError:
            raise ValueError("historical_request_timeout") from None
        except BrokerError as exc:
            if exc.category=="timeout":
                raise ValueError("historical_request_timeout") from None
            raise
        self.check()
        return result


class BoundedReader:
    """Read-only adapter; counts underlying calls, not logical lookups."""
    def __init__(self, broker, budget):
        self.broker=broker
        self.budget=budget
    def wallet(self):
        return self.budget.call(self.broker.wallet)
    def order(self, cid):
        return self.budget.call(self.broker.order,cid)
    def fills_page(self, pid, cursor, **kw):
        # The frozen demo client predates the upper-bound keyword. Bind
        # before I/O so an exception during a real read cannot cause a retry.
        from inspect import signature
        fn=self.broker.fills_page
        try:
            signature(fn).bind(pid,cursor,**kw)
        except TypeError:
            if set(kw)!={"start_time_us","end_time_us"}:raise
            start,end=kw["start_time_us"],kw["end_time_us"]
            if type(start) is not int or type(end) is not int or not 0<start<end:
                raise ValueError("invalid_accounting_window")
            params={"product_ids":str(pid),"page_size":50,"start_time":start,"end_time":end}
            if cursor:params["after"]=cursor
            return self.budget.call(self.broker._request,"GET","/v2/fills",
                                    params=params,auth=True,envelope=True)
        return self.budget.call(fn,pid,cursor,**kw)
    def _request(self, method, path, **kw):
        if method!="GET" or kw.get("auth") is not True or not path.startswith("/v2/orders/"):
            raise ValueError("historical_read_only_required")
        return self.budget.call(self.broker._request,method,path,**kw)


def recover_trade(broker,scope,cid,backlog,*,budget=None):
    from recover_trading.broker import DeltaDemo, DEMO_API
    if type(broker) is not DeltaDemo or DEMO_API!=bo.DEMO_ENDPOINT or not isinstance(scope,Scope) or not scope.valid():
        raise ValueError("demo_client_scope_required")
    budget=QueryBudget() if budget is None else budget
    if type(budget) is not QueryBudget:raise ValueError("invalid_history_budget")
    broker=BoundedReader(broker,budget)
    if backlog.get("status")!="pending":
        raise ValueError("accounting_not_pending")
    anchor,end=backlog["anchor"],backlog["upper_bound"]
    if type(anchor) is not int or type(end) not in (int,float) or not isfinite(end) or not 0<anchor<end:
        raise ValueError("invalid_accounting_window")
    if not ident(cid) or type(backlog["entry_order_id"]) is not int or backlog["entry_order_id"]<=0:
        raise ValueError("invalid_accounting_identity")
    if type(backlog["side"]) is not int or backlog["side"] not in (-1,1):
        raise ValueError("invalid_accounting_identity")
    if type(backlog["contracts"]) is not int or type(backlog["filled"]) is not int or not 0<backlog["filled"]<=backlog["contracts"]:
        raise ValueError("invalid_accounting_identity")
    seed=bo.Seed(cid,anchor,backlog["side"],backlog["contracts"],backlog["stop"],
        backlog["target"],tuple(backlog["protective_ids"]),tuple(backlog["reduction_clients"]))
    if len(seed.protective_ids)>256 or len(seed.reduction_clients)>256:
        raise ValueError("historical_lineage_limit")
    if (any(type(i) is not int or i<=0 or i==backlog["entry_order_id"] for i in seed.protective_ids)
        or len(set(seed.protective_ids))!=len(seed.protective_ids)
        or any(not ident(c) or c==cid for c in seed.reduction_clients)
        or len(set(seed.reduction_clients))!=len(seed.reduction_clients)):
        raise ValueError("invalid_accounting_lineage")
    def wallet_owner():
        usd=[r for r in broker.wallet()["result"] if r.get("asset_symbol")=="USD"]
        if len(usd)!=1 or str(usd[0].get("user_id"))!=scope.account_id:
            raise ValueError("wrong_account")
    wallet_owner()
    def lookup(**kwargs):
        row=bo.lookup_order(broker,scope,start_time_us=max(1,anchor-60)*1000000,
                            end_time_us=int(bo.dec(end)*1000000),**kwargs)
        if bo.integer(row["product_id"])!=scope.product_id or (row.get("product_symbol") is not None and row["product_symbol"]!=scope.symbol):
            raise ValueError("wrong_order_product")
        if "client_id" in kwargs and row.get("client_order_id")!=kwargs["client_id"]:
            raise ValueError("wrong_order_client_id")
        if "order_id" in kwargs and row.get("id")!=kwargs["order_id"]:
            raise ValueError("wrong_order_id")
        if str(row.get("user_id"))!=scope.account_id:
            raise ValueError("wrong_order_account")
        if not max(1,anchor-60)<=bo.stamp(row["created_at"])<=end:
            raise ValueError("order_outside_accounting_window")
        return row
    entry=lookup(client_id=cid)
    fills,complete=bo.page(lambda pid,cursor:broker.fills_page(pid,cursor,
        start_time_us=anchor*1000000,end_time_us=int(bo.dec(end)*1000000)),scope.product_id,limit=20)
    if not complete:raise ValueError("incomplete_fill_history")
    for f in fills:
        if f.get("product_symbol") is not None and f["product_symbol"]!=scope.symbol:
            raise ValueError("wrong_product_row")
        if not anchor<bo.stamp(f["created_at"])<=end:
            raise ValueError("fill_outside_accounting_window")
        if f.get("user_id") is not None and str(f["user_id"])!=scope.account_id:
            raise ValueError("wrong_order_account")
    receipt=bo.terminal_entry_receipt(scope,seed,entry,fills,now=end)
    if (receipt.order_id!=backlog["entry_order_id"] or receipt.filled!=backlog["filled"]
        or not receipt.filled or not equal(receipt.fill_price,backlog["entry_price"])
        or not equal(receipt.entry_fee,backlog["entry_fee"])):
        raise ValueError("accounting_entry_mismatch")
    present={bo.integer(f["order_id"]) for f in fills}
    reductions=[]
    for client_id in seed.reduction_clients:
        row=lookup(client_id=client_id)
        if row["id"] in present:reductions.append(row)
    for rid in seed.protective_ids:
        if rid in present:reductions.append(lookup(order_id=rid))
    unknown=present-{receipt.order_id}-{r["id"] for r in reductions}
    if unknown:
        if len(unknown)!=1 or seed.protective_ids or seed.reduction_clients:
            raise ValueError("unattributed_fill")
        rid=next(iter(unknown))
        row=lookup(order_id=rid)
        if bo.recover_protective_order(scope,seed,entry,row,receipt)!=rid:
            raise ValueError("unattributed_fill")
        seed=replace(seed,protective_ids=(rid,))
        reductions.append(row)
    result=bo.replay(scope,seed,entry,reductions,fills,now=end)
    if result["signed_size"]!=0 or result["exited"]!=receipt.filled:
        raise ValueError("historical_close_incomplete")
    wallet_owner()
    budget.check()
    # Canonical identities for cross-record ownership checks at persistence.
    result["exit_reason"]=bo.exit_reason(seed,reductions)
    result["fill_ids"]=tuple(sorted(str(f["id"]) for f in fills))
    result["order_ids"]=tuple(sorted(present))
    return result

def enrich_accounting(scope,cid,backlog,recovered,*,funding=None,now):
    """Pure verified economics projection. Never treat missing funding as zero."""
    from .execution_contract import EntryReceipt
    if not isinstance(scope,Scope) or not scope.valid() or backlog.get("status")!="pending":
        raise ValueError("accounting_scope_invalid")
    r=recovered["receipt"]
    if (not isinstance(r,EntryReceipt) or not r.valid(scope,cid,backlog["contracts"])
        or not r.terminal or r.order_id!=backlog["entry_order_id"]
        or r.filled!=backlog["filled"] or not r.filled
        or not equal(r.fill_price,backlog["entry_price"])
        or not equal(r.entry_fee,backlog["entry_fee"])
        or recovered["signed_size"]!=0 or recovered["exited"]!=r.filled):
        raise ValueError("accounting_evidence_mismatch")
    fill_ids=recovered.get("fill_ids")
    order_ids=recovered.get("order_ids")
    if (not isinstance(fill_ids,tuple) or not fill_ids or any(not ident(i) for i in fill_ids)
        or len(set(fill_ids))!=len(fill_ids)
        or not isinstance(order_ids,tuple) or len(order_ids)<2
        or any(type(i) is not int or i<=0 for i in order_ids)
        or len(set(order_ids))!=len(order_ids) or r.order_id not in order_ids):
        raise ValueError("accounting_fill_identity_required")
    start,end=backlog["anchor"],backlog["upper_bound"]
    first,last=r.first_fill_at,recovered["last_fill"]
    if first is None or not start<first<=last<=end<=now:
        raise ValueError("accounting_timestamp_mismatch")
    units=bo.dec(backlog["contract_units"])
    ep,xp=bo.dec(r.fill_price),bo.dec(recovered["average_exit"])
    ef,xf=bo.dec(r.entry_fee),bo.dec(recovered["exit_fee"])
    side=backlog["side"]
    if type(side) is not int or side not in (-1,1) or min(units,ep,xp)<=0 or min(ef,xf)<0:
        raise ValueError("accounting_economics_invalid")
    gross=side*(xp-ep)*units*r.filled
    seed=bo.Seed(cid,start,side,backlog["contracts"],backlog["stop"],backlog["target"])
    paid=None
    if isinstance(funding,bo.FundingEvidence) and funding.valid(scope,seed,now,last):
        # A funding observation spanning a subsequent trade is not attributable.
        if funding.through<=end:
            paid=bo.dec(funding.paid_usd)
    return dict(entry_id=cid,entry_order_id=r.order_id,filled=r.filled,exit_reason=recovered.get("exit_reason","unclassified_exchange_close"),
        entry_price=bo.number(ep),exit_price=bo.number(xp),
        entry_fee=bo.number(ef),exit_fees=bo.number(xf),
        exchange_entry_at=first,exchange_exit_at=last,
        gross_usd=bo.number(gross),funding_paid=bo.number(paid) if paid is not None else None,
        net_usd=bo.number(gross-ef-xf-paid) if paid is not None else None,
        funding_source=funding.source if paid is not None else None,
        fill_ids=tuple(sorted(fill_ids)),order_ids=tuple(sorted(order_ids)),
        accounting_status="verified_as_observed" if paid is not None else "funding_pending")
