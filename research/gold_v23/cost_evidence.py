"""Decision quotes are benchmarks, not observed arrival or trigger prices."""
from hashlib import sha256
from contextlib import closing
import json


def key(entry):
    return sha256(entry.encode()).hexdigest() if entry else None


def decision(row, context):
    q=row.get("quote") or {}
    if not q:return None
    plan=row.get("selection") or {}
    owner=context.get("owner") or {}
    cid,kind=context.get("dispatch",(None,None))
    side=plan.get("side") or getattr(owner.get("plan"),"side",None)
    d=dict(spread=q["ask"]-q["bid"],observed_at=q["observed_at"],side=side,
           entry_key=key(cid if kind=="entry" else owner.get("entry_id")),
           command=kind,reference=None,reference_kind=None)
    if kind in ("entry","close") and side in (-1,1):
        buy=side==1 if kind=="entry" else side==-1
        d.update(reference=q["ask" if buy else "bid"],reference_kind="decision_quote")
    if plan and side and "economics" in row:
        px=q["ask" if side==1 else "bid"]
        gain=side*(plan["target"]-px)
        loss=side*(px-plan["stop"])
        cost=sum(row["economics"][k] for k in ("commission","adverse_execution","funding"))
        d.update(gross_rr=gain/loss if loss>0 else None,
                 net_rr=(gain-cost)/(loss+cost) if loss+cost>0 else None,
                 estimated_per_unit=cost)
    return d


def reconcile(r,contract_units,refs):
    units=r.get("filled")*contract_units if r.get("filled") and contract_units else None
    side=r.get("side")
    d={k:r.get(k) for k in ("family","entry_fee","exit_fees","funding_paid","gross_usd",
                             "net_usd","exit_reason","exchange_entry_at","exchange_exit_at",
                             "initial_stop","final_stop","initial_target","final_target")}
    d["entry_key"]=key(r.get("entry_id"))
    for leg in ("entry","exit"):
        price=r.get(leg+"_price")
        fee=d["entry_fee" if leg=="entry" else "exit_fees"]
        ref=refs.get(leg,{})
        sign=side if leg=="entry" else -side if side else None
        t=r.get("exchange_"+leg+"_at")
        observed=ref.get("observed_at")
        usable=t is not None and observed is not None and observed<=t and ref.get("reference") and sign
        d[leg+"_price"]=price
        d[leg+"_commission_bps"]=10000*fee/(units*price) if units and price and fee is not None else None
        d[leg+"_reference"]=ref.get("reference") if usable else None
        d[leg+"_decision_to_fill_seconds"]=t-observed if usable else None
        d[leg+"_adverse_difference"]=sign*(price-ref["reference"]) if usable and price else None
    a,b,f=d["entry_fee"],d["exit_fees"],d["funding_paid"]
    d["round_trip_commission"]=a+b if None not in (a,b) else None
    d["fees_and_funding"]=a+b+f if None not in (a,b,f) else None
    cost=refs.get("entry",{}).get("estimated_per_unit")
    d["estimated_total"]=cost*units if units and cost is not None else None
    x,y=d["entry_adverse_difference"],d["exit_adverse_difference"]
    d["cost_vs_decision"]=a+b+f+(x+y)*units if units and None not in (a,b,f,x,y) else None
    d["difference_vs_estimate"]=(d["cost_vs_decision"]-d["estimated_total"]
        if None not in (d["cost_vs_decision"],d["estimated_total"]) else None)
    d["slippage_attribution"]="unknown_without_arrival_and_trigger_quotes"
    return d


def closures(journal,store,unit):
    with closing(journal.connect(True)) as db:
        data=db.execute("select payload from closed order by rowid desc limit 20").fetchall()
    out=[]
    for (payload,) in data:
        r=json.loads(payload)
        out.append(reconcile(r,unit,store.references(key(r.get("entry_id")))))
    return out
