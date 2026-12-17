"""Explicit future transport binding to the existing Delta India Demo client.

No client construction, credential reads, automatic activation, polling or
service registration. Test with an offline injected module, not an account.
An authenticated caller still has to collect and normalize complete current
position/order/fill evidence, obtain exclusive ownership and approve release.
"""
from decimal import Decimal,InvalidOperation
from .execution_contract import Scope,integer

DEMO_ENDPOINT="https://cdn-ind.testnet.deltaex.org"

def positive_string(x):
    if not isinstance(x,str):return False
    try:v=Decimal(x)
    except InvalidOperation:return False
    return v.is_finite() and v>0

def check_wire(request,pid):
    if not isinstance(request,dict) or set(request)!={"method","path","payload"} or request["path"]!="/v2/orders":
        raise ValueError("unsupported_wire_request")
    p=request["payload"]
    if not isinstance(p,dict) or type(p.get("product_id")) is not int or p["product_id"]!=pid or not integer(p.get("size")) or p["size"]<=0:
        raise ValueError("invalid_wire_scope")
    if request["method"]=="PUT":
        if set(p)!={"id","product_id","size","stop_price"} or not integer(p["id"]) or p["id"]<=0 or not positive_string(p["stop_price"]):
            raise ValueError("invalid_single_leg_amendment")
        return
    fields={"product_id","side","size","order_type","reduce_only","client_order_id"}
    if request["method"]!="POST" or p.get("side") not in ("buy","sell") or p.get("order_type")!="market_order" or type(p.get("reduce_only")) is not bool:
        raise ValueError("invalid_order_request")
    cid=p.get("client_order_id")
    if not isinstance(cid,str) or len(cid)!=32 or any(c not in "0123456789abcdef" for c in cid):
        raise ValueError("invalid_client_id")
    if p["reduce_only"]:
        if set(p)!=fields:raise ValueError("invalid_reduce_only_request")
    elif (set(p)!=fields|{"bracket_stop_loss_price","bracket_take_profit_price","bracket_stop_trigger_method"}
          or p["bracket_stop_trigger_method"]!="mark_price"
          or not positive_string(p["bracket_stop_loss_price"]) or not positive_string(p["bracket_take_profit_price"])):
        raise ValueError("invalid_bracket_entry")

class LegacyDemoTransport:
    def __init__(self,broker,scope):
        # Import the existing separately packaged client only on explicit
        # construction. This module has no client creation or credential path.
        from recover_trading.broker import DeltaDemo,DEMO_API
        if type(broker) is not DeltaDemo or DEMO_API!=DEMO_ENDPOINT or not isinstance(scope,Scope) or not scope.valid():
            raise ValueError("existing_demo_client_required")
        self._broker=broker;self.scope=scope
    def account_product_check(self):
        # Reuse the V2.2 USD wallet owner/product contract. Never return raw
        # wallet data or credentials. Endpoint/client checks repeated on use.
        from recover_trading.broker import DeltaDemo,DEMO_API
        if type(self._broker) is not DeltaDemo or DEMO_API!=DEMO_ENDPOINT:
            raise ValueError("demo_client_changed")
        result=self._broker.wallet()
        rows=[x for x in result["result"] if x.get("asset_symbol")=="USD"]
        if len(rows)!=1 or str(rows[0].get("user_id"))!=self.scope.account_id:
            raise ValueError("demo_account_mismatch")
        p=self._broker.product(self.scope.symbol)
        if p.get("symbol")!=self.scope.symbol or type(p.get("id")) is not int or p["id"]!=self.scope.product_id:
            raise ValueError("demo_product_mismatch")
        return dict(account_matches=True,product_matches=True,execution_effect="read_only",broker_position_verified=False)
    def dispatch(self,journal,cid,*,snapshot,now,modes,enabled=False):
        if enabled is not True:return dict(status="execution_disabled",execution_effect="none")
        if journal.scope!=self.scope:raise ValueError("journal_transport_scope_mismatch")
        # Read-only failures leave the reservation unattempted. The journal
        # still serializes the write and retains genuinely ambiguous sends.
        from time import monotonic
        started=monotonic()
        try:
            self.account_product_check()
        except Exception:
            return dict(status="broker_preflight_failed",execution_effect="none",transport_attempted=False)
        now+=int(monotonic()-started)
        def send(req):
            check_wire(req,self.scope.product_id)
            return self._broker._request(req["method"],req["path"],payload=req["payload"],auth=True)
        return journal.dispatch(cid,send,enabled=True,snapshot=snapshot,now=now,modes=modes)
