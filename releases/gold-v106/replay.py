"""Run from an isolated audit copy. Usage: python -IB replay.py <tree> <evidence directory> <output> [candidate]."""
import sys,os,json,tempfile,hashlib,math,time,collections
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace,asdict
tree,audit,output=[Path(x).resolve() for x in sys.argv[1:4]]
candidate=len(sys.argv)>4
sys.path[:0]=[str(tree),str(audit/"auditlib"),str(audit)]
os.chdir(audit)
from prepare import load,sha,utc
import csv
D=load()
rt=D["runtime"][0]
model=rt[5]
assert rt[1:]==D["runtime"][1][1:]
assert sha(Path("input.jsonl.gz").read_bytes())==json.load(open("integrity.json"))["vm_input_sha256"]
# Use the audit's already inspected candle and tape loader. It exports only
# public observations. The audit's original network and SQL isolation stays on.
import research.gold_v23 as package
assert Path(package.__file__).resolve().is_relative_to(tree)
import evidence as ev
from research.gold_v23.arbitration import Candidate,REGISTRY,margins,arbitrate
from research.gold_v23.market_features import Economics
from research.gold_v23.backtest_features import NativeAdapter
from research.gold_v23.risk_allocation import RiskPolicy
from research.gold_v23 import arbitration
class Observed(NativeAdapter):
    def spread(self,b,c):return c.ask-c.bid
adapter=Observed()
counts=collections.Counter()
expected={(int(x["scan_id"]),x["family"],int(x["side"]=="long")*2-1):x
          for x in csv.DictReader(open("replayed-directions.csv"))}
digest=hashlib.sha256()
if candidate:
    from research.gold_v23.decision_evidence import record,encode
    from research.gold_v23.continuity_evidence import Coverage
    from research.gold_v23.candle_observer import observe
    from research.gold_v23.cost_evidence import decision
    cov=Coverage()
    sample=output.with_suffix(".blobs").open("wb")
history=None
for i,(ts,status,effect,b,close,q,rows,warnings,meta,mg,qty) in enumerate(D["scan"],1):
    if status!="no_enabled_opportunity":continue
    if b!=history:
        series=tuple(ev.raw[t] for t in range(b-216000,b,300))
        history=b
    assert series[-1].close==close
    cfg=SimpleNamespace(**q)
    features=replace(adapter.features(series,cfg),bid=q["bid"],ask=q["ask"],as_of=q["observed_at"])
    assert features.valid()
    mark=q["mark"]
    # A positive budget witness only. All historical rejections precede sizing.
    e=Economics(model["tick"],model["contract_units"],1.,model["max_contracts"],
        mark*2*model["commission_bps"]/10000,mark*2*model["slippage_bps"]/10000,mark*model["funding_bps_per_8h"]/10000)
    candidates=[];families=[]
    for fam,_,_,fn in REGISTRY:
        _,state,mode,dirs=next(r for r in rows if r[0]==fam)
        f=dict(family=fam,status=state,mode=mode,directions=[])
        families.append(f)
        sigs={x.setup.side:x.setup for x in adapter.signals(fam,series,cfg)}
        if len(sigs)!=len(dirs):counts["availability_differences"]+=1
        for side,reason,logged,failed,score in dirs:
            setup=sigs[side];kw={"entry":q["ask"] if side==1 else q["bid"]}
            if hasattr(setup,"as_of"):kw["as_of"]=q["observed_at"]
            x=Candidate(fam,b,replace(setup,**kw))
            vals=margins(x)
            assert vals.keys()==logged.keys() and all(abs(vals[k]-logged[k])<1e-7 for k in vals)
            assert reason=="strategy_declined" and fn(x.setup,**e.kwargs()) is None
            counts["declined"]+=1
            candidates.append(x)
            f["directions"].append(dict(side=side,reason=reason,margins=logged,failed=failed,score=score))
    ar=arbitrate(features,e,tuple(candidates))
    assert not ar.ranked and ar.selected is None and ar.status==status and effect=="none"
    assert len(ar.diagnostics)==len(candidates) and all(r.reason=="strategy_declined" for r in ar.diagnostics)
    counts["cycles"]+=1
    if candidate:
        event=dict(observed_at=ts,status=status,market=dict(boundary=b),quote=q,
            family_evaluations=families,warnings=[{"code":w} for w in warnings],execution_effect=effect,
            release_identity=dict(source_commit=rt[3][-40:],manifest_sha256="measurement-only"))
        ctx=dict(native=(features,e,candidates,RiskPolicy(.01,.2)))
        row=record(event,ctx)
        row["continuity"]=cov.observe(series,ts)
        row["anomaly"]=observe(series,row["continuity"])
        row["cost"]=decision(row,ctx)
        for f in row["families"]:
            for dr in f["directions"]:
                dec=dr["decisive"]
                ref=expected[i,f["family"][5:],dr["side"]]
                assert dec["line"]==int(ref["condition_line"]) and dec["return_line"]==int(ref["return_line"]), (i,dec,ref)
                assert abs(dec["actual"]-float(ref["observed"]))<1e-7 and abs(dec["required"]-float(ref["threshold"]))<1e-7
                counts["diagnostics_matched"]+=1
        blob=encode(row)
        sample.write(len(blob).to_bytes(4,"little")+blob)
    digest.update(repr((ts,b,ar.status,ar.diagnostics,effect)).encode())
assert counts["declined"]==13963 and counts["availability_differences"]==33
output.write_text(json.dumps(dict(counts=counts,sha256=digest.hexdigest()),indent=2))
print(output.read_text())
