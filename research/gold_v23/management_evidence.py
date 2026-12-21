"""Observe completed management work. No dispatch or journal mutation."""
from contextlib import closing
from dataclasses import asdict,replace
import json
from .contracts import Position
from .execution_contract import equal
from .cost_evidence import key
from .demo_execution import MANAGERS
from . import profit_retention as retention


def explain_position(position,update,tick):
    plan=position.plan
    d=MANAGERS[plan.family](position,update,tick=tick)
    eligible=None
    if d.action=="update_target":
        eligible=plan.side*(d.target-position.current_target)>0
    elif d.action=="maintain":
        eligible=False
    progress=plan.side*(update.close-position.fill)
    distance=plan.side*(position.current_target-position.fill)
    guards=dict(progress=progress,target_distance=distance,
                protected_move=plan.side*(position.current_stop-position.fill))
    if plan.family=="mark_trend_pullback":
        from .trend_pullback import Policy
        policy=Policy()
        costs=plan.costs_per_unit if update.costs_per_unit is None else update.costs_per_unit
        guards.update(alignment=update.trend_aligned,momentum=update.momentum_confirmed,
            remaining_extensions=policy.max_extensions-position.extensions,
            required_progress=distance*policy.extension_trigger,
            required_protection=costs,structure=update.next_structural_target)
    return dict(native=asdict(d),target_extension_selected=eligible,target_conditions=guards,
                target_check=("superseded" if eligible is None else "extension" if eligible else "no_extension"),
                update=asdict(update),initial_stop=plan.stop,initial_target=plan.target,
                current_stop=position.current_stop,current_target=position.current_target,
                extensions=position.extensions,fill=position.fill)


def capture(context,event):
    owner=context.get("owner") or {}
    cid,kind=context.get("dispatch",(None,None))
    receipt=context.get("receipt") or {}
    m=dict(lifecycle=event.get("lifecycle"),decision=event.get("management"),
           command=key(cid),kind=kind,submitted=receipt.get("transport_attempted"),
           acknowledged=True if receipt.get("status")=="acknowledged" and receipt.get("transport_attempted") else None,
           outcome=receipt.get("status"),entry_key=key(owner.get("entry_id")))
    if "management" not in context:return m
    snap,sample,prepared,now=context["management"]
    m["protected"]=snap.protected()
    m["observed_stop"]=snap.stop
    m["observed_target"]=snap.target
    m["prepared"]=prepared.get("status")
    m["command"]=key(prepared.get("command_id") or cid)
    if not owner or owner.get("entry_id")!=snap.entry_id or not sample["update"]:
        m["reconstruction"]="owner_or_update_missing"
        return m
    p=owner["plan"]
    q=abs(snap.signed_size)
    if not q or q!=owner.get("owned_qty") or not equal(owner.get("fill"),snap.fill):
        m["reconstruction"]="ownership_changed"
        return m
    if not owner.get("entry_terminal") or not (equal(owner.get("stop"),snap.stop)
            and equal(owner.get("target"),snap.target)):
        m["reconstruction"]="reconciled_owner_unavailable"
        return m
    plan=replace(p,contracts=q,risk_usd=p.risk_usd*q/p.contracts,net_reward_usd=p.net_reward_usd*q/p.contracts)
    pos=Position(plan,snap.fill,owner["stop"],owner["target"],owner["extensions"])
    m.update(explain_position(pos,sample["update"],snap.tick))
    m.update(family=p.family,side=p.side,reconstruction="native_observer",
             retention_status="not_evaluated")
    ep=sample.get("retention")
    if m["native"]["action"]=="maintain" and ep and ep.trade_id==owner["entry_id"] and ep.plan==plan and equal(ep.fill,snap.fill) and 0<=now-ep.last_at<=30:
        d=MANAGERS[p.family](pos,sample["update"],tick=snap.tick)
        result=retention.protection(ep,pos,timestamp=ep.last_at,mark=snap.mark,tick=snap.tick,
                                    minimum_gap=max(snap.tick,snap.ask-snap.bid),strategy_decision=d)
        m.update(retention_status=result.status,retention_stop=result.suggested_stop)
    return m


def ledger(journal):
    with closing(journal.connect(True)) as db:
        rows=db.execute("SELECT id,kind,status,payload FROM commands ORDER BY rowid DESC LIMIT 16").fetchall()
    for cid,kind,status,payload in rows:
        r=json.loads(payload)
        yield dict(command=key(cid),kind=kind,state=status,reason=r.get("reason"),
                   proposed_stop=r.get("stop"),proposed_target=r.get("target"),at=r.get("at"))
