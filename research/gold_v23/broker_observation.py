"""Read-only Delta Demo evidence normalization. No client creation or mutations."""
from dataclasses import dataclass, replace
from decimal import Decimal
from datetime import datetime
from math import isfinite
import time
from .execution_contract import Scope,Snapshot,EntryReceipt,CloseEvidence,ReductionReceipt
from .legacy_demo_transport import DEMO_ENDPOINT

def dec(x):
    if isinstance(x,bool):raise ValueError("invalid_number")
    n=Decimal(str(x))
    if not n.is_finite():raise ValueError("invalid_number")
    return n

def integer(x):
    n=dec(x)
    if n!=int(n):raise ValueError("fractional_contracts")
    return int(n)

def number(x):
    n=float(dec(x))
    if not isfinite(n):raise ValueError("invalid_number")
    return n

def stamp(x):
    if not isinstance(x,str):raise ValueError("timestamp_required")
    t=datetime.fromisoformat(x.replace("Z","+00:00"))
    if t.tzinfo is None:raise ValueError("timezone_required")
    return t.timestamp()

def warn(code):return dict(code=code,severity="warning")

# Fixed schema names only: never emit arbitrary response keys or values.
_SCHEMA_FIELDS = frozenset("""
result meta net_equity available_balance asset_symbol user_id symbol id
product_id contract_unit_currency settling_asset quoting_asset notional_type
tick_size contract_value size entry_price margin_mode created_at side
reduce_only unfilled_size state client_order_id order_id price fill_price
commission fee fee_currency timestamp mark_price quotes best_bid best_ask
stop_price stop_order_type stop_trigger_method after role
meta_data new_position settling_asset_symbol average_fill_price
bracket_stop_loss_price bracket_take_profit_price entry_price
""".split())

def missing_field_diagnostic(exc):
    """Expose a bounded schema diagnostic, not response bodies or credentials."""
    if not isinstance(exc, KeyError):
        return {}
    key = exc.args[0] if len(exc.args) == 1 else None
    field = key if type(key) is str and key in _SCHEMA_FIELDS else "unknown_schema_field"
    tb = exc.__traceback__
    stage = "unknown"
    while tb is not None:
        frame = tb.tb_frame
        if frame.f_globals.get("__name__") == __name__:
            name = frame.f_code.co_name
            if name in ("_collect", "position_rows", "page", "order_qty",
                        "terminal_entry_receipt", "replay", "lookup_order",
                        "recover_protective_order", "position_identity", "fill_position_size"):
                stage = name
        tb = tb.tb_next
    return {"missing_field": field, "observation_stage": stage}

def position_rows(raw,pid):
    """Normalize only the observed product-scoped flat response."""
    if (type(raw) is dict and set(raw)=={"entry_price","size"}
            and type(raw["size"]) is int and raw["size"]==0
            and (raw["entry_price"] is None or dec(raw["entry_price"])==0)):
        return []
    rows=[raw] if isinstance(raw,dict) else raw
    if not isinstance(rows,list) or any(not isinstance(r,dict) or integer(r["product_id"])!=pid for r in rows):
        raise ValueError("invalid_positions")
    return rows

def scoped_positions(broker,scope):
    """Delta real-time size and price must agree with a fully identified open row."""
    pid=scope.product_id
    raw=broker.positions(pid)
    if type(raw) is not dict or set(raw)!={"size","entry_price"} or not integer(raw["size"]):
        return position_rows(raw,pid)
    # The margined endpoint can lag. Never use it alone to infer exposure or flatness.
    details=broker.margined_positions(pid)
    if not isinstance(details,list) or len(details)!=1:
        raise ValueError("invalid_positions")
    row=position_rows(details,pid)[0]
    if str(row.get("user_id"))!=scope.account_id:
        raise ValueError("wrong_account")
    if (row.get("product_symbol")!=scope.symbol or row.get("symbol",scope.symbol)!=scope.symbol
            or row.get("margin_mode")!="isolated" or integer(row["size"])!=integer(raw["size"])
            or dec(row["entry_price"])!=dec(raw["entry_price"]) or dec(raw["entry_price"])<=0
            or stamp(row["created_at"])<=0):
        raise ValueError("position_lineage_mismatch")
    return details

def page(fetch,pid,limit=5):
    rows=[];cursor=None;seen=set()
    for _ in range(limit):
        x=fetch(pid,cursor)
        batch=x["result"];meta=x["meta"]
        if not isinstance(batch,list) or not isinstance(meta,dict):raise ValueError("invalid_page")
        for row in batch:
            if not isinstance(row,dict) or integer(row["product_id"])!=pid:raise ValueError("wrong_product_row")
            rows.append(row)
        cursor=meta.get("after")
        if cursor is None or cursor=="":return rows,True
        if not isinstance(cursor,str) or cursor in seen:raise ValueError("invalid_cursor")
        seen.add(cursor)
    return rows,False

@dataclass(frozen=True)
class Seed:
    client_id:str
    anchor:int
    side:int
    contracts:int
    stop:float
    target:float
    # Prior verified protective IDs and durable reduce-only command client IDs.
    protective_ids:tuple=()
    reduction_clients:tuple=()

@dataclass(frozen=True)
class FundingEvidence:
    scope:Scope
    entry_id:str
    paid_usd:float
    through:int|float
    complete:bool
    source:str
    def valid(self,scope,seed,now,last_fill):
        return (self.scope==scope and self.entry_id==seed.client_id and self.complete is True
            and type(self.through) in (int,float) and isfinite(self.through) and last_fill<=self.through<=now
            and isinstance(self.source,str) and bool(self.source.strip())
            and isfinite(number(self.paid_usd)))

@dataclass(frozen=True)
class Observation:
    snapshot:Snapshot|None
    entry:EntryReceipt|None
    close:CloseEvidence|None
    reduction:ReductionReceipt|None
    warnings:tuple
    fill_chain_complete:bool=False
    source:str="delta_demo_read_only"
    execution_effect:str="none"

def order_qty(r,pid,side,reduce):
    if integer(r["product_id"])!=pid or r["side"]!=side or r["reduce_only"] is not reduce:
        raise ValueError("order_scope_mismatch")
    q,left=integer(r["size"]),integer(r["unfilled_size"])
    if q<=0 or not 0<=left<=q:raise ValueError("invalid_order_quantity")
    state=r["state"]
    if state not in ("closed","cancelled","canceled") or state=="closed" and left:
        raise ValueError("nonterminal_order")
    oid=r["id"]
    if type(oid) is not int or oid<=0:raise ValueError("invalid_order_id")
    return oid,q-left

def terminal_entry_receipt(scope, seed, entry, fills, *, now):
    """Verify terminal entry independently of historical exit attribution."""
    pid = scope.product_id
    side = "buy" if seed.side == 1 else "sell"

    oid, qty = order_qty(entry, pid, side, False)

    if entry.get("client_order_id") != seed.client_id:
        raise ValueError("entry_receipt_mismatch")

    if integer(entry["size"]) != seed.contracts:
        raise ValueError("entry_receipt_mismatch")

    if entry.get("user_id") is not None:
        if str(entry["user_id"]) != scope.account_id:
            raise ValueError("wrong_order_account")

    if dec(entry["bracket_stop_loss_price"]) != dec(seed.stop):
        raise ValueError("initial_bracket_mismatch")

    if dec(entry["bracket_take_profit_price"]) != dec(seed.target):
        raise ValueError("initial_bracket_mismatch")

    seen = set()
    filled = 0
    entry_times = []
    value = fee = Decimal(0)

    for f in fills:
        if integer(f["order_id"]) != oid:
            continue

        if not seed.anchor <= stamp(f["created_at"]) <= now:
            raise ValueError("ambiguous_fill_time")

        fid = f["id"]

        if isinstance(fid, bool) or not isinstance(fid, (str, int)):
            raise ValueError("duplicate_or_invalid_fill")

        if not str(fid) or str(fid) in seen:
            raise ValueError("duplicate_or_invalid_fill")

        seen.add(str(fid))

        if (integer(f["product_id"]) != pid
                or f["settling_asset_symbol"] != "USD"
                or f["side"] != side):
            raise ValueError("fill_currency_or_scope")

        if f.get("user_id") is not None:
            if str(f["user_id"]) != scope.account_id:
                raise ValueError("wrong_order_account")

        n = integer(f["size"])
        px = dec(f["price"])
        commission = dec(f["commission"])

        if n <= 0 or px <= 0 or commission < 0:
            raise ValueError("invalid_fill_economics")

        filled += n
        entry_times.append(stamp(f['created_at']))
        value += n * px
        fee += commission

    if filled != qty:
        raise ValueError("fill_quantity_mismatch")

    avg = value / filled if filled else None

    if avg is not None:
        if abs(avg - dec(entry["average_fill_price"])) > Decimal("0.00000001"):
            raise ValueError("entry_average_mismatch")

    receipt = EntryReceipt(
        scope, seed.client_id, oid, True, filled,
        float(avg) if filled else None,
        float(fee) if filled else None,
        min(entry_times) if entry_times else None
    )

    if not receipt.valid(scope, seed.client_id, seed.contracts):
        raise ValueError("entry_receipt_mismatch")

    return receipt


def recover_protective_order(scope, seed, entry, order, receipt):
    """Validate a previously unobserved historical bracket exit."""
    side = "sell" if seed.side == 1 else "buy"

    oid, qty = order_qty(
        order, scope.product_id, side, True
    )

    kind = order.get("stop_order_type")

    if kind not in ("stop_loss_order", "take_profit_order"):
        raise ValueError("unattributed_fill")

    expected = seed.stop if kind == "stop_loss_order" else seed.target

    if (
        str(order.get("user_id")) != scope.account_id
        or order.get("product_symbol") != scope.symbol
        or order.get("bracket_order") is not True
        or order.get("stop_trigger_method") != "mark_price"
        or order.get("margin_mode") != "isolated"
        or order.get("state") != "closed"
        or qty != receipt.filled
        or integer(order["size"]) != receipt.filled
        or dec(order["stop_price"]) != dec(expected)
        or oid == receipt.order_id
    ):
        raise ValueError("unattributed_fill")

    meta = order.get("meta_data", {})

    if (
        meta.get("parent_type") != "position"
        or meta.get("parent_id") !=
            f"{scope.account_id}_{scope.symbol}"
        or dec(meta["entry_price"]) !=
            dec(entry["average_fill_price"])
    ):
        raise ValueError("unattributed_fill")

    created = stamp(order["created_at"])
    opened = stamp(entry["created_at"])

    if not seed.anchor <= opened <= created <= opened + 60:
        raise ValueError("unattributed_fill")

    return oid


def fill_position_size(fill):
    """Normalize the observed nested position size, including decimal strings.

    Missing evidence remains missing; no inferred exposure or default zero.
    """
    metadata = fill["meta_data"]
    if not isinstance(metadata, dict):
        raise ValueError("invalid_fill_position_metadata")
    position = metadata["new_position"]
    if not isinstance(position, dict):
        raise ValueError("invalid_fill_position_metadata")
    return integer(position["size"])


def replay(scope,seed,entry,reductions,fills,*,now):
    """Replay from a previously verified flat anchor, never from arbitrary fills.

    Funding is deliberately separate: fills alone do not establish settlement.
    """
    pid=scope.product_id;side="buy" if seed.side==1 else "sell";opp="sell" if seed.side==1 else "buy"
    oid,qty=order_qty(entry,pid,side,False)
    if entry.get("client_order_id")!=seed.client_id or integer(entry["size"])!=seed.contracts:
        raise ValueError("entry_receipt_mismatch")
    if dec(entry["bracket_stop_loss_price"])!=dec(seed.stop) or dec(entry["bracket_take_profit_price"])!=dec(seed.target):
        raise ValueError("initial_bracket_mismatch")
    allowed={};clients={}
    for r in reductions:
        rid,n=order_qty(r,pid,opp,True)
        if rid==oid or rid in allowed:raise ValueError("duplicate_reduction")
        cid=r.get("client_order_id")
        if rid not in seed.protective_ids and cid not in seed.reduction_clients:
            raise ValueError("unowned_reduction")
        allowed[rid]=n
        if cid in seed.reduction_clients:
            if cid in clients:raise ValueError("duplicate_reduction_client")
            clients[cid]=rid
    ordered=[];seen=set()
    for f in fills:
        t=stamp(f["created_at"])
        if t<seed.anchor:continue
        if not seed.anchor<t<=now:raise ValueError("ambiguous_fill_time")
        fid=f["id"]
        if isinstance(fid,bool) or not isinstance(fid,(str,int)) or not str(fid) or str(fid) in seen:
            raise ValueError("duplicate_or_invalid_fill")
        seen.add(str(fid));ordered.append((t,f))
    ordered.sort(key=lambda x:x[0])
    if any(a[0]==b[0] for a,b in zip(ordered,ordered[1:])):raise ValueError("ambiguous_fill_order")
    q=filled=exited=0;entry_value=exit_value=entry_fee=exit_fee=Decimal(0)
    counts={k:0 for k in allowed}
    for _,f in ordered:
        if integer(f["product_id"])!=pid or f["settling_asset_symbol"]!="USD":raise ValueError("fill_currency_or_scope")
        n=integer(f["size"]);px=dec(f["price"]);fee=dec(f["commission"]);rid=integer(f["order_id"])
        if n<=0 or px<=0 or fee<0:raise ValueError("invalid_fill_economics")
        if rid==oid and f["side"]==side and not exited:
            q+=n;filled+=n;entry_value+=n*px;entry_fee+=fee
        elif rid in allowed and f["side"]==opp and filled==qty and n<=q:
            q-=n;exited+=n;exit_value+=n*px;exit_fee+=fee;counts[rid]+=n
        else:raise ValueError("unattributed_fill")
        if fill_position_size(f)!=seed.side*q:raise ValueError("fill_chain_mismatch")
    if filled!=qty or counts!=allowed:raise ValueError("fill_quantity_mismatch")
    avg=entry_value/filled if filled else None
    if avg is not None and abs(avg-dec(entry["average_fill_price"]))>Decimal("0.00000001"):raise ValueError("entry_average_mismatch")
    receipt=EntryReceipt(scope,seed.client_id,oid,True,filled,float(avg) if avg is not None else None,float(entry_fee) if filled else None, next((t for t,f in ordered if integer(f['order_id'])==oid),None))
    return dict(receipt=receipt,signed_size=seed.side*q,entry_average=float(avg) if avg is not None else None,
        last_fill=ordered[-1][0] if ordered else seed.anchor,exited=exited,average_exit=float(exit_value/exited) if exited else None,exit_fee=float(exit_fee),reductions={c:allowed[rid] for c,rid in clients.items()})



def historical_orders_page(
    broker, product_id, after=None, *,
    start_time_us=None, end_time_us=None
):
    params = {
        "product_ids": str(product_id),
        "page_size": 50,
    }
    for name, value in (
        ("start_time", start_time_us),
        ("end_time", end_time_us),
    ):
        if value is not None:
            if type(value) is not int or value <= 0:
                raise ValueError("invalid_order_time_filter")
            params[name] = value

    if start_time_us is not None and end_time_us is not None:
        if start_time_us > end_time_us:
            raise ValueError("invalid_order_time_range")

    if after:
        params["after"] = after

    return broker._request(
        "GET",
        "/v2/orders/history",
        params=params,
        auth=True,
        envelope=True,
    )


def lookup_order(broker, scope, *, client_id=None, order_id=None,
                 start_time_us=None, end_time_us=None):

    if (client_id is None) == (order_id is None):
        raise ValueError("invalid_lookup_identity")

    try:
        if client_id is not None:
            row = broker.order(client_id)
        else:
            if type(order_id) is not int or order_id <= 0:
                raise ValueError("invalid_order_id")
            row = broker._request(
                "GET", "/v2/orders/" + str(order_id), auth=True
            )
    except Exception as exc:
        from recover_trading.broker import BrokerError
        if not isinstance(exc, BrokerError):
            raise
        if exc.exchange_code != "order_not_found":
            raise

        rows, complete = page(
            lambda pid, cursor: historical_orders_page(
                broker, pid, cursor,
                start_time_us=start_time_us,
                end_time_us=end_time_us
            ),
            scope.product_id,
            limit=20
        )

        if not complete:
            raise ValueError("incomplete_order_history")

        ids = [r.get("id") for r in rows]
        if any(type(i) is not int or i <= 0 for i in ids):
            raise ValueError("invalid_historical_order_id")
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate_historical_order")

        matches = [
            r for r in rows
            if (
                r.get("client_order_id") == client_id
                if client_id is not None
                else r.get("id") == order_id
            )
        ]

        if len(matches) != 1:
            raise ValueError("historical_order_unresolved")

        row = matches[0]

    if integer(row["product_id"]) != scope.product_id:
        raise ValueError("wrong_order_product")

    if row.get("user_id") is not None:
        if str(row["user_id"]) != scope.account_id:
            raise ValueError("wrong_order_account")

    if client_id is not None:
        if row.get("client_order_id") != client_id:
            raise ValueError("wrong_order_client_id")
    elif row.get("id") != order_id:
        raise ValueError("wrong_order_id")

    return row


@dataclass(frozen=True)
class CurrentExposure:
    scope:Scope
    observed_at:float
    signed_size:int
    active_order_ids:tuple
    def flat(self):
        return self.signed_size == 0 and not self.active_order_ids

def read_current_exposure(broker, scope, *, clock=time.time):
    """Current venue exposure only; never infer journal ownership or terminality."""
    from recover_trading.broker import DeltaDemo, DEMO_API
    if type(broker) is not DeltaDemo or DEMO_API != DEMO_ENDPOINT or not isinstance(scope, Scope) or not scope.valid():
        raise ValueError("demo_client_scope_required")
    start=clock()
    wallet=broker.wallet()
    usd=[r for r in wallet["result"] if r.get("asset_symbol")=="USD"]
    if len(usd)!=1 or str(usd[0].get("user_id"))!=scope.account_id:
        raise ValueError("wrong_account")
    product=broker.product(scope.symbol)
    if (product.get("id")!=scope.product_id or product.get("symbol")!=scope.symbol
        or product.get("contract_unit_currency")!="XAUT"
        or product.get("settling_asset",{}).get("symbol")!="USD"
        or product.get("quoting_asset",{}).get("symbol")!="USD"
        or product.get("notional_type")!="vanilla"):
        raise ValueError("unsupported_product")
    rows=scoped_positions(broker,scope)
    live=[r for r in rows if integer(r["size"])]
    if len(live)>1:raise ValueError("multiple_positions")
    if live and live[0].get("margin_mode")!="isolated":
        raise ValueError("isolated_margin_required")
    for row in rows:
        if row.get("user_id") is not None and str(row["user_id"])!=scope.account_id:
            raise ValueError("wrong_account")
    orders,complete=page(broker.active_orders_page,scope.product_id)
    if not complete:raise ValueError("incomplete_orders")
    ids=tuple(r["id"] for r in orders)
    if any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("invalid_active_order_ids")
    for row in orders:
        if row.get("user_id") is not None and str(row["user_id"])!=scope.account_id:
            raise ValueError("wrong_order_account")
    end=clock()
    if not isfinite(start) or not isfinite(end) or not 0<=end-start<=30:
        raise ValueError("exposure_read_stale")
    return CurrentExposure(scope,end,integer(live[0]["size"]) if live else 0,tuple(sorted(ids)))

def verify_current_flatness(broker, scope, *, clock=time.time):
    """Two complete scoped reads; not atomic, and not submission evidence."""
    start=clock()
    first=read_current_exposure(broker,scope,clock=clock)
    second=read_current_exposure(broker,scope,clock=clock)
    if first.scope!=second.scope or first.signed_size!=second.signed_size:
        raise ValueError("position_changed_during_read")
    if first.active_order_ids!=second.active_order_ids:
        raise ValueError("orders_changed_during_read")
    if not 0<=first.observed_at-start<=second.observed_at-start<=30:
        raise ValueError("exposure_read_stale")
    return second

def exit_reason(seed,reductions):
    if len(reductions)==1:
        leg=reductions[0]
        if (integer(leg["id"]) in seed.protective_ids and leg.get("bracket_order") is True
            and leg.get("stop_trigger_method")=="mark_price" and leg.get("reduce_only") is True):
            kind=leg.get("stop_order_type")
            if kind=="stop_loss_order":return "stop_loss"
            if kind=="take_profit_order":return "take_profit"
    return "unclassified_exchange_close"


class Collector:
    """Requires a caller-created existing authenticated DeltaDemo client.

    Reads wallet/product/positions/orders/fills/ticker only. No private key
    access, leverage setter or generic mutation interface is exposed.
    """
    def __init__(self,broker,scope,*,clock=time.time):
        from recover_trading.broker import DeltaDemo,DEMO_API
        if type(broker) is not DeltaDemo or DEMO_API!=DEMO_ENDPOINT or not isinstance(scope,Scope) or not scope.valid():
            raise ValueError("demo_client_scope_required")
        self.broker=broker;self.scope=scope;self.clock=clock
    def collect(self,*,seed=None,leverage=None,funding_paid=None,pending_reduction=None,defer_exit_history=False):
        # leverage/funding must be supplied from independently checked
        # venue evidence; do not silently assume 20x or zero funding.
        try:return self._collect(seed,leverage,funding_paid,pending_reduction,defer_exit_history)
        except Exception as exc:
            diagnostic = warn("broker_evidence_unavailable")
            diagnostic["error_type"] = type(exc).__name__
            diagnostic.update(missing_field_diagnostic(exc))
            known_codes = ('ambiguous_fill_order', 'ambiguous_fill_time', 'current_size_mismatch', 'demo_client_scope_required', 'demo_endpoint_changed', 'duplicate_historical_order', 'duplicate_or_invalid_fill', 'duplicate_reduction', 'duplicate_reduction_client', 'entry_average_mismatch', 'entry_receipt_mismatch', 'fill_chain_mismatch', 'fill_currency_or_scope', 'fill_quantity_mismatch', 'fractional_contracts', 'historical_order_unresolved', 'incomplete_fill_history', 'incomplete_order_history', 'incomplete_orders', 'initial_bracket_mismatch', 'invalid_active_order_ids', 'invalid_cursor', 'invalid_fill_economics', 'invalid_fill_position_metadata', 'invalid_historical_order_id', 'invalid_lookup_identity', 'invalid_number', 'invalid_order_id', 'invalid_order_quantity', 'invalid_page', 'invalid_positions', 'invalid_seed', 'isolated_margin_required', 'leverage_evidence_required', 'multiple_positions', 'nonterminal_order', 'normalized_snapshot_invalid', 'order_scope_mismatch', 'orders_changed_during_read', 'position_changed_during_read', 'position_lineage_mismatch', 'protective_receipt_mismatch', 'quote_stale_or_wrong_scope', 'reduction_receipt_mismatch', 'timestamp_required', 'timezone_required', 'unattributed_fill', 'unowned_reduction', 'unsupported_product', 'wallet_owner_changed', 'wrong_account', 'wrong_order_account', 'wrong_order_client_id', 'wrong_order_id', 'wrong_order_product', 'wrong_product_row')
            if type(exc) is ValueError and str(exc) in known_codes:
                diagnostic["validation_code"] = str(exc)
            from recover_trading import broker as broker_module
            broker_error = getattr(broker_module, "BrokerError", None)
            if broker_error is not None and isinstance(exc, broker_error):
                diagnostic.update(broker_module.error_detail(exc))
            return Observation(None,None,None,None,(diagnostic,))
    def _collect(self,seed,leverage,funding_paid,pending_reduction,defer_exit_history=False):
        from recover_trading.broker import DeltaDemo,DEMO_API
        b=self.broker;s=self.scope;pid=s.product_id
        if type(b) is not DeltaDemo or DEMO_API!=DEMO_ENDPOINT:raise ValueError("demo_endpoint_changed")
        start=self.clock()
        wallet=b.wallet()
        w=[x for x in wallet["result"] if x.get("asset_symbol")=="USD"]
        if len(w)!=1 or str(w[0].get("user_id"))!=s.account_id:raise ValueError("wrong_account")
        p=b.product(s.symbol)
        if (p.get("symbol")!=s.symbol or p.get("id")!=pid or p.get("contract_unit_currency")!="XAUT"
            or p.get("settling_asset",{}).get("symbol")!="USD" or p.get("quoting_asset",{}).get("symbol")!="USD"
            or p.get("notional_type")!="vanilla"):raise ValueError("unsupported_product")
        # Net equity metadata, not wallet balance mislabeled as equity.
        equity=number(wallet["meta"]["net_equity"]);available=number(w[0]["available_balance"])
        tick=number(p["tick_size"]);units=number(p["contract_value"])
        if leverage is None:raise ValueError("leverage_evidence_required")
        rows=scoped_positions(b,s)
        live=[r for r in rows if integer(r["size"])]
        if len(live)>1:raise ValueError("multiple_positions")
        pos=live[0] if live else None
        q=integer(pos["size"]) if pos else 0
        if pos and pos.get("margin_mode")!="isolated":raise ValueError("isolated_margin_required")
        orders,complete=page(b.active_orders_page,pid)
        if not complete:raise ValueError("incomplete_orders")
        ids=[r["id"] for r in orders]
        if any(type(x) is not int or x<=0 for x in ids) or len(ids)!=len(set(ids)):raise ValueError("invalid_active_order_ids")
        receipt=close=reduction=None;chain=False;warnings=[];entry_id=None
        verified_entry=None
        if seed is not None:
            if not isinstance(seed,Seed) or seed.side not in (-1,1) or type(seed.anchor) is not int or seed.anchor<=0 or seed.anchor>start:raise ValueError("invalid_seed")
            try:
                history_start=max(1,seed.anchor-60)*1000000
                entry=lookup_order(b,s,client_id=seed.client_id,
                    start_time_us=history_start)
                reductions=[]
                for cid in seed.reduction_clients:
                    r=lookup_order(b,s,client_id=cid,
                        start_time_us=history_start)
                    if r.get("client_order_id")!=cid:raise ValueError("reduction_receipt_mismatch")
                    reductions.append(r)
                fills,full=page(lambda product,after:b.fills_page(product,after,start_time_us=seed.anchor*1000000),pid,limit=20)
                if not full:raise ValueError("incomplete_fill_history")

                if not q and not orders:
                    verified_entry=terminal_entry_receipt(
                        s,seed,entry,fills,now=self.clock()
                    )

                # Only previously observed protective IDs may be resolved by numeric GET.
                present={integer(f["order_id"]) for f in fills}
                for rid in seed.protective_ids:
                    if rid in present:
                        r=lookup_order(b,s,order_id=rid,
                            start_time_us=history_start)
                        if r.get("id")!=rid:raise ValueError("protective_receipt_mismatch")
                        reductions.append(r)
                replay_seed = seed

                if (
                    not q and not orders
                    and verified_entry is not None
                    and verified_entry.filled > 0
                    and not seed.protective_ids
                    and not seed.reduction_clients
                ):
                    unknown = present - {verified_entry.order_id}

                    if len(unknown) == 1:
                        rid = next(iter(unknown))

                        try:
                            historical = lookup_order(
                                b, s, order_id=rid,
                                start_time_us=history_start
                            )
                        except ValueError as exc:
                            # Delayed history is not proof of a foreign fill.
                            # Keep the independently verified terminal receipt.
                            if str(exc) in ("historical_order_unresolved",
                                            "incomplete_order_history"):
                                raise
                            raise ValueError("unattributed_fill") from None
                        except KeyError:
                            raise ValueError("unattributed_fill") from None

                        recovered = recover_protective_order(
                            s, seed, entry,
                            historical, verified_entry
                        )

                        if recovered != rid:
                            raise ValueError("unattributed_fill")

                        replay_seed = replace(
                            seed, protective_ids=(rid,)
                        )

                        reductions.append(historical)

                replayed=replay(s,replay_seed,entry,reductions,fills,now=self.clock())
                if replayed["signed_size"]!=q:raise ValueError("current_size_mismatch")
                receipt=replayed["receipt"];chain=True
                if q:
                    if abs(dec(pos["entry_price"])-dec(replayed["entry_average"]))>Decimal("0.00000001") or not seed.anchor<=stamp(pos["created_at"])<=self.clock():raise ValueError("position_lineage_mismatch")
                    entry_id=seed.client_id
                elif receipt.filled and not orders:
                    if not isinstance(funding_paid,FundingEvidence) or not funding_paid.valid(s,seed,self.clock(),replayed["last_fill"]):
                        warnings.append(warn("funding_settlement_unverified"))
                    else:
                        reason=exit_reason(replay_seed,reductions)
                        close=CloseEvidence(s,seed.client_id,receipt.filled,replayed["average_exit"],replayed["exit_fee"],number(funding_paid.paid_usd),True,reason,replayed["last_fill"])
                if pending_reduction in replayed["reductions"]:
                    reduction=ReductionReceipt(s,pending_reduction,True,replayed["reductions"][pending_reduction],True)
            except ValueError as exc:
                historical_missing = str(exc) in (
                    "historical_order_unresolved",
                    "incomplete_order_history",
                    "incomplete_fill_history",
                )
                # The operational journal can defer an unseen exit to its accounting
                # worker. Never assign that fill, or release an unresolved entry.
                # Both exposure reads, wallet, order and quote checks still apply.
                if (defer_exit_history is True and str(exc)=="unattributed_fill"
                        and verified_entry is not None and verified_entry.terminal and verified_entry.filled>0
                        and str(entry.get("user_id"))==s.account_id and entry.get("product_symbol")==s.symbol
                        and not seed.reduction_clients and not seed.protective_ids and not pending_reduction):
                    historical_missing=True
                if q or orders or not historical_missing:
                    raise

                # Only retain a receipt already independently verified above.
                # No receipt means the ambiguous submission remains unresolved.
                receipt = verified_entry
                close = reduction = None
                chain = False
                warnings.append(
                    warn("historical_attribution_unavailable")
                )
        elif q:
            # Never synthesize an entry ID for someone else's position.
            return Observation(None,None,None,None,(warn("unowned_broker_position"),))
        # A second exposure read detects obvious races; not an atomic venue snapshot.
        again=scoped_positions(b,s)
        def position_identity(rs):
            if not isinstance(rs,list):raise ValueError("invalid_positions")
            return sorted((integer(r["product_id"]),integer(r["size"]),str(r.get("entry_price")),str(r.get("created_at")),str(r.get("margin_mode"))) for r in rs)
        if position_identity(again)!=position_identity(rows):raise ValueError("position_changed_during_read")
        again_orders,done=page(b.active_orders_page,pid)
        if not done or sorted(again_orders,key=lambda r:r["id"])!=sorted(orders,key=lambda r:r["id"]):raise ValueError("orders_changed_during_read")
        w2=[x for x in b.wallet()["result"] if x.get("asset_symbol")=="USD"]
        if len(w2)!=1 or str(w2[0].get("user_id"))!=s.account_id:raise ValueError("wallet_owner_changed")
        t=b.ticker(s.symbol);end=self.clock()
        if end-start>30 or end<start or t.get("symbol")!=s.symbol or t.get("product_id")!=pid or type(t.get("timestamp")) is not int or not 0<=int(end*1000000)-t["timestamp"]<=30000000:
            raise ValueError("quote_stale_or_wrong_scope")
        legs={};other=0;pending=False
        for r in orders:
            kind=r.get("stop_order_type")
            if (q and kind in ("stop_loss_order","take_profit_order") and kind not in legs and r.get("state")=="pending"
                and r.get("reduce_only") is True and r.get("stop_trigger_method")=="mark_price"
                and r.get("side")==("sell" if q>0 else "buy") and integer(r["size"])==abs(q) and integer(r["unfilled_size"])==abs(q)):
                legs[kind]=r
            else:
                other+=1;pending|=r.get("reduce_only") is False
        sl=legs.get("stop_loss_order");tp=legs.get("take_profit_order")
        snap=Snapshot(s,int(end),number(t["mark_price"]),tick,units,equity,available,number(leverage),q,observed_at=end if end!=int(end) else None,
            entry_id=entry_id,fill=number(pos["entry_price"]) if pos else None,
            stop=number(sl["stop_price"]) if sl else None,target=number(tp["stop_price"]) if tp else None,
            stop_id=sl["id"] if sl else None,target_id=tp["id"] if tp else None,
            bracket_size=abs(q) if sl and tp else 0,pending_entry=pending,orders_complete=True,position_complete=True,
            other_orders=other,bid=number(t["quotes"]["best_bid"]),ask=number(t["quotes"]["best_ask"]),
            mark_triggered=bool(sl and tp),reduce_only_legs=bool(sl and tp))
        if not snap.valid(s,int(end)):raise ValueError("normalized_snapshot_invalid")
        if q and not snap.protected():warnings.append(warn("protective_coverage_unverified"))
        return Observation(snap,receipt,close,reduction,tuple(warnings),chain)
