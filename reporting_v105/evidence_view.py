"""Bounded, read-only projection shared by all three clients."""
from .capture import COMMIT, MANIFEST
from .contract import FAMILIES, encode


def fields(d, keys):
    out={}
    for k in keys.split():
        v=(d or {}).get(k)
        if type(v) in (int,float,bool) or isinstance(v,str) and len(v)<=160:
            out[k]=v
    return out


def stamp(at,now,failures=0):
    age=now-at if type(at) in (int,float) and 0<at<=now else None
    status=("unavailable" if age is None else "current" if age<=30 else "delayed" if age<=60 else "stale")
    return dict(status=status,observed_at=at if age is not None else None,published_at=now,
                age_seconds=age,failures=failures)


def summarize(rows, scope, now):
    if not rows:return stamp(None,now)
    totals={k:dict(evaluated=0,missing=0,outside_window=0,in_session_missing=0,no_setup=0,declines=0,unique=0,latest={}) for k in FAMILIES}
    seen=set()
    sample=dict(**stamp(rows[0]["at"],now),basis="at_publication",newest=rows[0]["at"],oldest=rows[-1]["at"],scans=len(rows),
                families=totals,anomalies=[],management=[],commands=[])
    parts=sample["sections"]={}
    failures={k:0 for k in ("planner","continuity","anomaly","management","quote","reference","closures","commands")}
    flagged=set()
    for r in rows:
        ident=r["release"]
        if (r["schema"]!="gold-evidence.1" or r["account_scope"]!=scope or r["at"]>now
            or ident["source_commit"]!=COMMIT or ident["manifest_sha256"]!=MANIFEST
            or ident["loaded_source_verified"] is not True):
            raise ValueError("scope")
        cost=r.get("cost") or {}
        for k,at,bad in (
            ("planner",r["at"] if r.get("families") else None,"rank_warning" in r),
            ("continuity",r["at"] if r.get("continuity") else None,r.get("continuity",{}).get("status")=="unknown"),
            ("anomaly",r["at"] if r.get("anomaly") else None,r.get("anomaly",{}).get("status")=="unknown"),
            ("quote",cost.get("observed_at"),"cost_warning" in r),
            ("reference",cost.get("observed_at") if cost.get("reference") else None,"cost_warning" in r),
            ("closures",max((z.get("exchange_exit_at") or 0 for z in r.get("closed_costs",[])),default=None),"closure_warning" in r),
            ("management",r["at"] if any((r.get("management") or {}).get(k) for k in ("family","kind")) else None,"management_warning" in r),
            ("commands",r["at"] if r.get("command_states") else None,"management_warning" in r)):
            failures[k]+=int(bad)
            if bad or at is not None:parts.setdefault(k,stamp(None if bad else at,now))
        for f in r["families"]:
            t=totals[f["family"]]
            t["evaluated"]+=int(f["status"]=="evaluated")
            if f["status"]=="feature_evidence_unavailable":
                orb=r.get("continuity",{}).get("opening_range") if f["family"]==FAMILIES[-1] else None
                t["outside_window"]+=int(orb=="outside_window")
                t["in_session_missing"]+=int(orb=="in_session_missing")
                t["missing"]+=int(orb!="outside_window")
            t["no_setup"]+=int(f.get("reason")=="setup_conditions_not_met")
            for d in f.get("directions",[]):
                if d.get("reason")!="strategy_declined":continue
                key=(f["family"],d["side"],r["boundary"])
                t["declines"]+=1
                t["unique"]+=int(key not in seen)
                seen.add(key)
                t["latest"].setdefault(str(d["side"]),dict(at=r["at"],boundary=r["boundary"],
                    **fields(d.get("decisive"),"condition category operator required actual distance status line")))
        if r.get("continuity") and "continuity" not in sample:
            c=r["continuity"]
            view=fields(c,"status rolling_complete daily_vwap prior_vwap_ready vwap_eligible opening_range certified observed_lag_seconds boundary")
            if c.get("status")=="observed":
                view.update(missing_tape=len(c["missing_tape"]),missing_bars=len(c["missing_candles"]),
                    last_gaps=[int(n) for n in c["missing_tape"][-5:]],
                    sources={k:[fields(z,"start status volume_matches ohlc_matches identical_prints print_count")
                        for z in v[:3]] for k,v in c["sources"].items() if k in ("recent","continuous","operational")})
            sample["continuity"]=dict(at=r["at"],**view)
        a=r.get("anomaly",{})
        if a and "anomaly_status" not in sample:sample["anomaly_status"]=a["status"]
        if a.get("flags") and len(flagged)<4 and a["start"] not in flagged:
            flagged.add(a["start"])
            sample["anomalies"].append(dict(flags=[x for x in a["flags"] if isinstance(x,str) and len(x)<50],
                **fields(a,"start high low range wick atr atr_change volume tape_certified")))
        if r.get("cost") and "quote" not in sample:
            sample["quote"]=fields(r["cost"],"observed_at spread")
        if (r.get("cost") or {}).get("reference") and "reference" not in sample:
            sample["reference"]=fields(r["cost"],"observed_at reference command gross_rr net_rr estimated_per_unit")
        if "closed_costs" in r and "closures" not in sample:
            sample["closures"]=[fields(z,"family exchange_exit_at exit_reason entry_fee exit_fees round_trip_commission funding_paid fees_and_funding entry_commission_bps exit_commission_bps estimated_total cost_vs_decision difference_vs_estimate entry_adverse_difference exit_adverse_difference net_usd") for z in r["closed_costs"][:4]]
        m=r.get("management") or {}
        if (m.get("family") or m.get("kind")) and len(sample["management"])<5:
            sample["management"].append(dict(at=r["at"],**fields(m,"family kind submitted acknowledged outcome initial_stop initial_target current_stop current_target retention_status retention_stop target_check"),
                native=fields(m.get("native"),"action reason stop target"),decision=fields(m.get("decision"),"action reason status")))
        if r.get("command_states") and not sample["commands"]:
            sample["commands"]=[fields(z,"kind state reason at proposed_stop proposed_target") for z in r["command_states"][:6]]
    for k,n in failures.items():
        parts.setdefault(k,stamp(None,now))["failures"]=n
    sample["anomaly_status"]=parts["anomaly"]["status"]
    sample["incomplete_scans"]=sum(bool(r.get("incomplete")) for r in rows)
    for k in ("continuity","quote","reference"):
        if k in sample:sample[k].update(freshness=parts[k]["status"])
    if "continuity" in sample:
        sample["continuity"]["source_status"]=sample["continuity"].get("status")
        sample["continuity"]["status"]=parts["continuity"]["status"]
    return sample


def read_evidence(scope, now, health, store=None, *, journal=None, unit=None):
    writer=fields(health if isinstance(health,dict) else {},"last_persisted failed dropped queued error limit_mib retention_days worker_alive delayed incomplete drop_reason pending_seconds")
    try:
        from research.gold_v23.decision_evidence import Store
        from research.gold_v23.evidence_retention import inspect
        store=store or Store()
        rows=store.recent(120)
        if rows and journal is not None:
            try:
                from research.gold_v23.cost_evidence import closures
                rows[0]["closed_costs"]=closures(journal,store,unit,binding=(scope,rows[0]['release']))
            except Exception:rows[0]["closure_warning"]="unavailable"
        summary=summarize(rows,scope,now)
        summary["storage"]=fields(inspect(store),"oldest latest used_bytes allocated_bytes retained saved expired evicted starts drops errors incomplete coverage_basis")
        if len(encode(summary))>24000:raise ValueError("oversized")
    except PermissionError:
        summary=dict(**stamp(None,now),reason="untrusted_storage")
    except Exception:
        summary=dict(**stamp(None,now),reason="read_unavailable")
    return dict(writer=writer,**summary)
