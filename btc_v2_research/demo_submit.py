"""Submission orchestration for simulated gateway acceptance tests.
No authenticated write transport is enabled by this module.
"""
from decimal import Decimal
from btc_v2_research.demo_execution_contract import verify_identity,SYMBOL,LEVERAGE

def submit_entry(*,gateway,journal,event,identity,expected_id,expected_parent,endpoint,side,quantity):
    verify_identity(identity,expected_id,expected_parent,endpoint)
    if journal.account!=expected_id:
        raise ValueError("journal identity mismatch")
    q=Decimal(str(quantity))
    if side not in ("buy","sell") or not q.is_finite() or q<=0 or q!=q.to_integral_value():
        raise ValueError("invalid entry")
    payload=dict(symbol=SYMBOL,side=side,size=int(q),leverage=LEVERAGE,kind="entry")
    oid,state=journal.reserve(event,payload)
    if state!="reserved":
        return dict(client_order_id=oid,state=state,submitted=False)
    if any(row[0]!=oid for row in journal.pending()):
        return dict(client_order_id=oid,state="blocked_pending",submitted=False)
    if not journal.claim(oid):
        return dict(client_order_id=oid,state="reconciliation_required",submitted=False)
    try:
        reply=gateway.submit_entry(dict(payload,client_order_id=oid))
    except Exception:
        return dict(client_order_id=oid,state="uncertain",submitted=None)
    # Only an explicit matching normalized acknowledgement resolves the intent.
    if isinstance(reply,dict) and reply.get("client_order_id")==oid and reply.get("state") in ("confirmed","rejected"):
        journal.resolve(oid,reply["state"])
        return dict(client_order_id=oid,state=reply["state"],submitted=True)
    return dict(client_order_id=oid,state="uncertain",submitted=None)
