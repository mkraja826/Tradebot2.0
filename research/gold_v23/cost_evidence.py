"""Decision quotes are benchmarks, not observed arrival or trigger prices."""
from hashlib import sha256
from contextlib import closing
from .shadow_trading import loads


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
    receipt=context.get("receipt") or {}
    d.update(command_key=key(cid),family=plan.get("family") or getattr(owner.get("plan"),"family",None),
             attempt_bound=bool(cid and receipt.get("transport_attempted") is True and
                                receipt.get("command_id")==cid and receipt.get("status") in ("unknown","acknowledged")))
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


def _linked(r,leg,ref):
    cid=r.get("entry_id")
    if (not cid or not r.get("family") or not r.get("filled") or ref.get("attempt_bound") is not True
        or ref.get("entry_key")!=key(cid) or ref.get("side")!=r.get("side")
        or ref.get("family")!=r["family"] or r.get("side") not in (-1,1)):
        return False
    b=r.get("accounting_backlog") or {}
    a=r.get("accounting_enrichment") or {}
    if a:
        if (a.get("entry_id")!=cid or a.get("filled")!=r["filled"] or b.get("filled")!=r["filled"]
            or b.get("side")!=r["side"] or not a.get("entry_order_id")
            or a["entry_order_id"]!=b.get("entry_order_id") or not a.get("fill_ids")
            or len(set(a["fill_ids"]))!=len(a["fill_ids"])
            or a["entry_order_id"] not in a.get("order_ids",())):return False
    elif r.get("status")!="closed":return False
    if leg=="entry":
        return ref.get("command")=="entry" and ref.get("command_key")==key(cid)
    # Verified historical recovery admits only the entry, observed bracket
    # legs and reductions matched by client ID. A unique non-bracket exit
    # maps to a command only if exactly one such client was admitted.
    clients=b.get("reduction_clients") or ()
    orders=a.get("order_ids") or ()
    return (ref.get("command")=="close" and r.get("exit_reason")=="unclassified_exchange_close"
        and len(clients)==1 and clients[0]!=cid and ref.get("command_key")==key(clients[0])
        and len(orders)==2 and len(set(orders))==2 and len(a.get("fill_ids",()))>=2
        and not set(orders).intersection(b.get("protective_ids",()))
        and a.get("exit_price")==r.get("exit_price") and a.get("exchange_exit_at")==r.get("exchange_exit_at"))


def reconcile(r,contract_units,refs):
    units=r.get("filled")*contract_units if r.get("filled") and contract_units else None
    side=r.get("side")
    refs={leg:ref for leg,ref in refs.items() if _linked(r,leg,ref)}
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
    cost=refs.get("entry",{}).get("estimated_per_unit") if d["entry_reference"] is not None else None
    d["estimated_total"]=cost*units if units and cost is not None else None
    x,y=d["entry_adverse_difference"],d["exit_adverse_difference"]
    d["cost_vs_decision"]=a+b+f+(x+y)*units if units and None not in (a,b,f,x,y) else None
    d["difference_vs_estimate"]=(d["cost_vs_decision"]-d["estimated_total"]
        if None not in (d["cost_vs_decision"],d["estimated_total"]) else None)
    d["slippage_attribution"]="unknown_without_arrival_and_trigger_quotes"
    return d


def closures(journal,store,unit,*,binding):
    with closing(journal.connect(True)) as db:
        journal.state(db)  # Scope check on the reporting-only connection.
        data=db.execute("select entry_id,payload from closed order by rowid desc limit 20").fetchall()
    out=[]
    for cid,payload in data:
        r=loads(payload)
        if not cid or cid!=r.get("entry_id"):raise ValueError("closure_identity")
        if not r.get("filled"):continue
        out.append(reconcile(r,unit,store.references(key(cid),binding=binding)))
    return out
