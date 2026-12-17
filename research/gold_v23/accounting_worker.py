"""Independent bounded accounting recovery. No execution transport."""
import time
import threading
from . import broker_observation as bo
from .historical_recovery import QueryBudget, recover_trade
from .execution_contract import Scope

def funding_identity(row):
    from uuid import UUID
    if row.get("uuid") is not None:
        value=UUID(row["uuid"])
        if value.int==0 or row["uuid"].lower() not in (str(value),value.hex):
            raise ValueError("invalid_funding_uuid")
        if row.get("id") is not None and bo.integer(row["id"])<=0:
            raise ValueError("invalid_funding_id")
        return str(value)
    n=bo.integer(row["id"])
    if n<=0:raise ValueError("invalid_funding_id")
    return n


def read_funding(broker,scope,cid,backlog,recovered,*,budget):
    from recover_trading.broker import DeltaDemo, DEMO_API
    if type(broker) is not DeltaDemo or DEMO_API!=bo.DEMO_ENDPOINT or not isinstance(scope,Scope) or not scope.valid():
        raise ValueError("demo_client_scope_required")
    receipt=recovered["receipt"]
    if receipt.scope!=scope or receipt.client_id!=cid or receipt.order_id!=backlog["entry_order_id"]:
        raise ValueError("funding_identity_mismatch")
    first,last=receipt.first_fill_at,recovered["last_fill"]
    anchor,end=backlog["anchor"],backlog["upper_bound"]
    if first is None or not anchor<first<=last<=end:
        raise ValueError("funding_window_invalid")
    def wallet():
        rows=[r for r in budget.call(broker.wallet)["result"] if r.get("asset_symbol")=="USD"]
        if len(rows)!=1 or str(rows[0].get("user_id"))!=scope.account_id:
            raise ValueError("funding_account_mismatch")
        asset=bo.integer(rows[0]["asset_id"])
        if asset<=0:raise ValueError("funding_asset_invalid")
        return asset
    asset=wallet()
    cursor=None;seen=set();ids=set();total=bo.dec(0)
    for _ in range(20):
        params=dict(asset_ids=str(asset),start_time=anchor*1000000,end_time=int(bo.dec(end)*1000000),
                    transaction_types="funding",page_size=100)
        if cursor:params["after"]=cursor
        page=budget.call(broker._request,"GET","/v2/wallet/transactions",
                         params=params,auth=True,envelope=True)
        if not isinstance(page["result"],list) or not isinstance(page["meta"],dict) or len(page["result"])>100:
            raise ValueError("invalid_funding_page")
        for row in page["result"]:
            rid=funding_identity(row);at=bo.stamp(row["created_at"])
            if rid in ids:raise ValueError("duplicate_funding_row")
            ids.add(rid)
            if (row["transaction_type"]!="funding" or bo.integer(row["asset_id"])!=asset
                or row["asset_symbol"]!="USD" or not anchor<=at<=end
                or (row.get("user_id") is not None and str(row["user_id"])!=scope.account_id)):
                raise ValueError("invalid_funding_row")
            if bo.integer(row["product_id"])==scope.product_id:
                # Settlement outside actual exposure cannot be attributed safely.
                if not first<=at<=last:raise ValueError("ambiguous_funding_ownership")
                total-=bo.dec(row["amount"])
        cursor=page["meta"].get("after")
        if cursor is None or cursor=="":
            if wallet()!=asset:raise ValueError("funding_asset_changed")
            return bo.FundingEvidence(scope,cid,bo.number(total),end,True,
                "bounded_demo_wallet_funding_as_observed")
        if not isinstance(cursor,str) or cursor in seen:raise ValueError("invalid_funding_cursor")
        seen.add(cursor)
    raise ValueError("incomplete_funding_history")


class RecoveryWorker:
    """One durable claim per poll; standalone loop, never started by import."""
    def __init__(self,journal,broker_factory,*,clock=time.time,poll_seconds=15):
        from .demo_execution import Journal
        if not isinstance(journal,Journal) or not callable(broker_factory) or not 1<=poll_seconds<=300:
            raise ValueError("invalid_recovery_worker")
        self.journal=journal;self.factory=broker_factory;self.clock=clock
        self.poll_seconds=poll_seconds;self.lock=threading.Lock()
        self.next_discovery=0
        self.discovery_index=0

    def step(self):
        if not self.lock.acquire(blocking=False):return "accounting_worker_busy"
        try:
            now=int(self.clock())
            pending=self.journal.accounting_pending(now=now)
            if not pending and now>=self.next_discovery:
                from .legacy_accounting import candidates,discover
                self.next_discovery=now+900
                legacy=list(candidates(self.journal))
                if legacy:
                    candidate=legacy[self.discovery_index%len(legacy)]
                    self.discovery_index+=1
                    if discover(self.journal,self.factory(),candidate,now,QueryBudget()):
                        return "accounting_legacy_discovered"
            if not pending:return "accounting_idle"
            cid,backlog=pending[0]
            # Atomic durable retry reservation, before any network calls.
            if not self.journal.accounting_retry(cid,now=now):return "accounting_claim_lost"
            broker=self.factory()
            budget=QueryBudget()
            recovered=recover_trade(broker,self.journal.scope,cid,backlog,budget=budget)
            funding=None
            try:
                funding=read_funding(broker,self.journal.scope,cid,backlog,recovered,budget=budget)
            except Exception:
                pass # Verified fills are still useful; funding remains pending.
            outcome=self.journal.accounting_enrich(cid,recovered,funding=funding,now=int(self.clock()))
            return outcome["status"]
        except Exception:
            return "accounting_retry_warning"
        finally:
            self.lock.release()

    def run(self,stop_event):
        while not stop_event.is_set():
            self.step()
            stop_event.wait(self.poll_seconds)
