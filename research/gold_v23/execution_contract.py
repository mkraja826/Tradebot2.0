"""Normalized supplied demo evidence and V2.2-compatible wire intents; no network."""
from dataclasses import dataclass
from decimal import Decimal
import json
from .contracts import finite
VERSION="gold-v23-demo-bridge.1"
APP_ID=0x47532833
EPS=1e-7
def ident(x):return isinstance(x,str) and 0<len(x)<=128 and x==x.strip()
def integer(x):return type(x) is int
def equal(a,b):return finite(a,b) and abs(a-b)<=EPS*max(1,abs(b))
def warning(code):return dict(code=code,severity="warning")
def result(status,**kw):return dict(status=status,execution_effect="none",**kw)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def tick_valid(x,tick):return finite(x,tick) and tick>0 and abs(x/tick-round(x/tick))<=1e-6

@dataclass(frozen=True)
class Scope:
    account_id:str
    product_id:int
    environment:str="delta_india_demo"
    symbol:str="XAUTUSD"
    def valid(self):
        return ident(self.account_id) and self.account_id.isdigit() and int(self.account_id)>0 and self.account_id!="26679287" and integer(self.product_id) and self.product_id>0 and (self.environment,self.symbol)==("delta_india_demo","XAUTUSD")

@dataclass(frozen=True)
class Snapshot:
    scope:Scope
    at:int
    mark:float
    tick:float
    contract_units:float
    equity:float
    available_margin:float
    leverage:float
    signed_size:int
    entry_id:str|None=None
    fill:float|None=None
    stop:float|None=None
    target:float|None=None
    stop_id:int|None=None
    target_id:int|None=None
    bracket_size:int=0
    pending_entry:bool=False
    orders_complete:bool=False
    position_complete:bool=False
    other_orders:int=0
    bid:float|None=None
    ask:float|None=None
    mark_triggered:bool=False
    reduce_only_legs:bool=False
    observed_at:float|None=None
    def valid(self,scope,now):
        if self.observed_at is not None and (not finite(self.observed_at) or int(self.observed_at)!=self.at):
            return False
        if not (self.scope==scope and scope.valid() and integer(self.at) and integer(now) and 0<=now-self.at<=30
                and finite(self.mark,self.tick,self.contract_units,self.equity,self.available_margin,self.leverage)
                and min(self.mark,self.tick,self.contract_units,self.equity)>0 and 0<=self.available_margin<=self.equity
                and 1<=self.leverage<=20 and integer(self.signed_size) and integer(self.bracket_size) and self.bracket_size>=0
                and integer(self.other_orders) and self.other_orders>=0 and type(self.pending_entry) is bool
                and self.position_complete is True and self.orders_complete is True
                and finite(self.bid,self.ask) and 0<self.bid<=self.ask):return False
        if not self.signed_size:
            return self.entry_id is None and self.fill is None and self.stop is None and self.target is None and self.stop_id is None and self.target_id is None and self.bracket_size==0
        return ident(self.entry_id) and finite(self.fill) and self.fill>0
    def flat(self):return not self.signed_size and not self.pending_entry and not self.other_orders
    def protected(self):
        s=1 if self.signed_size>0 else -1
        return bool(self.signed_size and integer(self.stop_id) and self.stop_id>0 and integer(self.target_id) and self.target_id>0 and self.stop_id!=self.target_id
            and self.bracket_size==abs(self.signed_size) and finite(self.stop,self.target) and min(self.stop,self.target)>0
            and s*(self.target-self.stop)>0 and tick_valid(self.stop,self.tick) and tick_valid(self.target,self.tick)
            and self.mark_triggered is True and self.reduce_only_legs is True and not self.other_orders)

@dataclass(frozen=True)
class EntryReceipt:
    scope:Scope
    client_id:str
    order_id:int
    terminal:bool
    filled:int
    fill_price:float|None
    entry_fee:float|None
    first_fill_at:float|None=None
    def valid(self,scope,cid,qty):
        return (self.scope==scope and self.client_id==cid and integer(self.order_id) and self.order_id>0 and type(self.terminal) is bool
            and integer(self.filled) and 0<=self.filled<=qty and (self.first_fill_at is None or (self.filled>0 and finite(self.first_fill_at) and self.first_fill_at>0)) and ((not self.filled and self.fill_price is None and self.entry_fee is None)
            or (self.filled>0 and finite(self.fill_price,self.entry_fee) and self.fill_price>0 and self.entry_fee>=0)))

@dataclass(frozen=True)
class CloseEvidence:
    scope:Scope
    entry_id:str
    filled:int
    average_exit:float
    exit_fees:float
    funding_paid:float
    complete:bool
    reason:str="unclassified_exchange_close"
    last_fill_at:float|None=None
    def valid(self,scope,cid,q):
        return self.scope==scope and self.entry_id==cid and self.complete is True and integer(self.filled) and self.filled==q and finite(self.average_exit,self.exit_fees,self.funding_paid) and self.average_exit>0 and self.exit_fees>=0 and ident(self.reason) and (self.last_fill_at is None or (finite(self.last_fill_at) and self.last_fill_at>0))

@dataclass(frozen=True)
class ReductionReceipt:
    scope:Scope
    client_id:str
    terminal:bool
    filled:int
    reduce_only:bool
    def valid(self,scope,cid,before,current):
        return (self.scope==scope and self.client_id==cid and self.terminal is True
            and self.reduce_only is True and integer(self.filled) and 0<=self.filled<before
            and current==before-self.filled)

def position_key(s):
    return [s.signed_size,s.entry_id,s.fill,s.stop,s.target,s.stop_id,s.target_id,
            s.bracket_size,s.mark_triggered,s.reduce_only_legs,s.other_orders,s.pending_entry]

def entry_compatible(p,s,budget,margin_budget):
    quote=s.ask if p.side==1 else s.bid
    # Do not widen brackets or increase size after planning. Reserve costs
    # at the current executable quote; venue margin and slippage still vary.
    units=p.contracts*s.contract_units
    risk=(p.side*(quote-p.stop)+p.costs_per_unit)*units
    reward=(p.side*(p.target-quote)-p.costs_per_unit)*units
    margin=(quote/s.leverage+p.costs_per_unit)*units
    return (s.flat() and tick_valid(p.stop,s.tick) and tick_valid(p.target,s.tick)
        and p.side*(s.mark-p.stop)>0 and p.side*(p.target-s.mark)>0
        and p.side*(quote-p.stop)>0 and reward>0 and risk>0
        and risk<=budget+EPS and margin<=min(margin_budget,s.available_margin)+EPS)


def wire(kind,scope,cid,plan=None,snapshot=None,value=None,quantity=None):
    """Existing Delta V2.2 API payload contract; not a network request."""
    pid=scope.product_id
    if kind=="entry":
        payload=dict(product_id=pid,side="buy" if plan.side==1 else "sell",size=plan.contracts,order_type="market_order",
            reduce_only=False,client_order_id=cid,bracket_stop_loss_price=format(Decimal(str(plan.stop)),"f"),bracket_take_profit_price=format(Decimal(str(plan.target)),"f"),bracket_stop_trigger_method="mark_price")
        return dict(method="POST",path="/v2/orders",payload=payload)
    if kind=="close":
        return dict(method="POST",path="/v2/orders",payload=dict(product_id=pid,side="sell" if snapshot.signed_size>0 else "buy",
            size=quantity,order_type="market_order",reduce_only=True,client_order_id=cid))
    if kind in ("update_stop","update_target"):
        # Reuse the existing one-leg amendment shape, not cancel/recreate.
        return dict(method="PUT",path="/v2/orders",payload=dict(id=snapshot.stop_id if kind=="update_stop" else snapshot.target_id,
            product_id=pid,size=abs(snapshot.signed_size),stop_price=format(Decimal(str(value)),"f")))
    raise ValueError("unsupported_command")

