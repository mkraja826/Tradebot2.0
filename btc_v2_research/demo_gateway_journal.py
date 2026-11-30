"""Commissioning integration: reserve operations without transmitting requests."""
from decimal import Decimal

def normalize(value):
    if isinstance(value,Decimal):
        if not value.is_finite():
            raise ValueError("nonfinite intent")
        return str(value)
    if isinstance(value,dict):
        return {k:normalize(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [normalize(v) for v in value]
    if isinstance(value,set):
        return sorted(normalize(v) for v in value)
    return value

def prepare_intent(*,gateway,journal,event,action,wallet_rows,fields):
    if action not in ("entry","exit","protect","amend","cancel"):
        raise ValueError("unknown operation")
    if journal.account!=gateway._binding.btc_id:
        raise ValueError("journal account mismatch")
    fields=dict(fields)
    if action in ("entry","exit","protect") and "client_order_id" in fields:
        raise ValueError("client order identifier is journal-owned")
    payload=dict(symbol="BTCUSD",action=action,fields=normalize(fields))
    oid,state=journal.reserve(event,payload)
    if state!="reserved":
        return dict(intent_id=oid,state=state,request=None,execution_eligible=False)
    if action in ("entry","exit","protect"):
        fields["client_order_id"]=oid
    request=gateway.prepare(action,wallet_rows=wallet_rows,**fields)
    # No claim or transmission: reserved state remains durable for commissioning.
    return dict(intent_id=oid,state="reserved",request=request,execution_eligible=False)
