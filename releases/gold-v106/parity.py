"""Offline matrix. No network clients or journal execution. Run once per tree."""
from dataclasses import replace,asdict
import json,hashlib,sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path.cwd()))
from research.gold_v23.tests import test_independent_strategy_matrix as fx
from research.gold_v23.execution_contract import Scope,wire
from research.gold_v23 import profit_retention as pr, risk_allocation as ra, arbitration as a
from research.gold_v23.contracts import Decision
out=[]
for case in fx.scenarios():
    for side in (1,-1):
        c,e,k,p,pos=fx.Matrix().prepared(case,side)
        scope=Scope("123",1)
        policy=ra.RiskPolicy(.01,.2)
        cap=ra.DemoCapital("delta_india_demo","XAUTUSD",1000,1000,20,True,False)
        opts={mode:a.arbitrate(c.features,e,[k],modes={p.family:mode}) for mode in ("enabled","shadow","disabled")}
        assert opts["enabled"].selected.plan==p and all(opts[x].selected is None for x in ("shadow","disabled"))
        allocation=ra.allocate(c.features,e,[k],cap,policy).allocation
        assert allocation and allocation.plan.contracts>0
        if len(sys.argv)>2:
            from research.gold_v23.decision_evidence import record,encode
            from research.gold_v23.management_evidence import explain_position
            event=dict(observed_at=c.features.as_of,status="prepared",family_evaluations=[
                dict(family=p.family,status="evaluated",mode="enabled",directions=[dict(side=side,score=opts["enabled"].selected.score)])])
            row=record(event,dict(native=(c.features,e,[k],policy)))
            assert row["ranking"][0]["family"]==p.family
            encode(row)
        held=[(pos,c.trail),(replace(pos,current_stop=c.protected_stop),c.target_update),(pos,c.exit_update)]
        dd=[c.module.manage(o,u,tick=e.tick) for o,u in held]
        assert [d.action for d in dd]==["update_stop","update_target","close"]
        if len(sys.argv)>2:
            for (o,u),d in zip(held,dd):
                assert explain_position(o,u,e.tick)["native"]==asdict(d)
                assert c.module.manage(o,u,tick=e.tick)==d
        qty=allocation.plan.contracts
        snap=SimpleNamespace(signed_size=qty*side,stop_id=2,target_id=3)
        commands=[wire("entry",scope,"fixture",plan=allocation.plan)]
        for d,v in zip(dd,[dd[0].stop,dd[1].target,None]):
            commands.append(wire(d.action,scope,"fixture",snapshot=snap,quantity=qty,value=v))
        opened=c.features.as_of
        ep=pr.open_episode("fixture",p,fill=p.entry,contract_units=e.contract_units,opened_at=opened,
            entry_fee_usd=.05,environment="delta_india_demo",symbol="XAUTUSD")
        for i,px in enumerate([p.entry-side*.1,p.entry+.9*(p.target-p.entry),p.entry+.8*(p.target-p.entry)],1):
            ep=pr.observe(ep,pr.Quote(opened+i,px if side==1 else px-.01,px+.01 if side==1 else px,.05))
        protection=pr.protection(ep,pos,timestamp=opened+3,mark=ep.last_exit_price,tick=.01,minimum_gap=.02,
            strategy_decision=Decision("maintain",c.hold_reason))
        assert protection.status=="proposed"
        out.append(dict(plan=p,arbitration=opts,sizing=allocation,management=dd,protection=protection,commands=commands))
assert len(out)==12
from datetime import date
raw=json.dumps(out,sort_keys=True,default=lambda v:v.isoformat() if isinstance(v,date) else asdict(v),allow_nan=False,separators=(',',':')).encode()
Path(sys.argv[1]).write_bytes(raw)
print(len(out),hashlib.sha256(raw).hexdigest())
