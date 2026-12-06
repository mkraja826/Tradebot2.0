"""Read-only operational readiness report for Recover Options V1.

Combines existing account evidence and scheduled research health. No trading
imports, signal selection, order generation, credentials, or network requests.
A passing diagnostic is not authorization to trade.
"""
import argparse, json, math, os, pathlib, subprocess, tempfile, time, unittest

ROOT=pathlib.Path("/var/lib")
TIMERS=("recover-options-v1-research.timer","recover-options-archive.timer",
        "recover-options-unified.timer","recover-options-forward.timer",
        "recover-options-performance.timer","recover-options-regime.timer")
ENGINES=("recover-btc-v3-demo.service","recover-gold-v2-mark-demo.service")
FILES={
    "closure":("recover-options-commission/closure-evidence.json","observed_at",86400),
    "margin":("recover-options-commission/margin-evidence.json","observed_at",3600),
    "position":("recover-options-commission/position-diagnostics.json","observed_at",3600),
    "lifecycle":("recover-options-lifecycle/latest.json","observed_at",3600),
    "research":("recover-options-unified/latest.json","completed_at",1800),
}

def read(path):
    with path.open("rb") as f:raw=f.read(262145)
    if len(raw)>262144:raise ValueError("report exceeds bound")
    v=json.loads(raw)
    if not isinstance(v,dict):raise ValueError("report not an object")
    return v

def assess(reports,states,now):
    checks={};ages={}
    for name,(_,key,max_age) in FILES.items():
        v=reports.get(name)
        stamp=v.get(key) if isinstance(v,dict) else None
        age=now-stamp if type(stamp) in (float,int) and math.isfinite(stamp) else None
        ages[name]=age
        checks[name+"_fresh"]=age is not None and 0<=age<=max_age
    def valid(name,fn):
        v=reports.get(name)
        try:return checks[name+"_fresh"] and v.get("execution_enabled") is False and bool(fn(v))
        except (TypeError,KeyError,ValueError,AttributeError):return False
    checks["commissioning_closed"]=valid("closure",lambda v:v["account_suffix"]=="4574" and v["flat"] is True and v["remaining_contracts"]==0 and v["review_required"] is False)
    checks["wallet_identity"]=valid("margin",lambda v:v["account_suffix"]=="4574" and v["account_verified"] is True and v["flat"] is True)
    checks["no_active_position"]=valid("position",lambda v:v["account_suffix"]=="4574" and v["actual_positions"]==0 and v["pending_orders"]==0 and v["closure_reconciled"] is True)
    checks["lifecycle_integrity"]=valid("lifecycle",lambda v:v["account_suffix"]=="4574" and v["chain_verified"] is True and v["reopen_replay_verified"] is True and v["review_required"] is False)
    checks["research_available"]=valid("research",lambda v:type(v["evaluated"]) is int and v["evaluated"]>0 and not v.get("errors") and not v.get("history_fetch_errors") and not v.get("evaluation_failures"))
    checks["all_research_timers_active"]=all(states.get(k)=="active" for k in TIMERS)
    checks["btc_gold_active"]=all(states.get(k)=="active" for k in ENGINES)
    blockers={
        "automated_close_reliability":"not independently verified",
        "actual_multi_leg_margin":"not independently verified",
        "live_position_quote_provenance":"not verified",
        "cross_account_exchange_mapping":"not fully verified",
        "active_portfolio_restart_recovery":"not exercised",
        "autonomous_execution_runtime":"not commissioned",
        "strategy_profitability":"not established",
    }
    return dict(mode="read_only_operational_readiness",observed_at=now,checks=checks,
                ages_seconds=ages,service_states=states,failed_checks=[k for k,v in checks.items() if not v],
                diagnostic_ready=all(checks.values()),deployment_blockers=blockers,
                autonomous_ready=False,execution_enabled=False,automatic_adoption=False)

def run(root=ROOT):
    reports={};errors={}
    for name,(path,_,_) in FILES.items():
        try:reports[name]=read(root/path)
        except (OSError,ValueError,TypeError) as e:errors[name]=type(e).__name__
    states={}
    for unit in TIMERS+ENGINES:
        try:
            p=subprocess.run(["systemctl","is-active",unit],capture_output=True,text=True,timeout=3)
            states[unit]=p.stdout.strip()[:40] or "unknown"
        except (OSError,subprocess.TimeoutExpired):states[unit]="unknown"
    out=assess(reports,states,int(time.time()));out["report_errors"]=errors
    return out

def publish(path,doc):
    p=pathlib.Path(path);data=json.dumps(doc,sort_keys=True,allow_nan=False).encode()
    if len(data)>16384:raise ValueError("report too large")
    fd,tmp=tempfile.mkstemp(prefix=".readiness-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class Tests(unittest.TestCase):
    def fixture(self):
        t=100000
        r={k:{key:t,"execution_enabled":False,"account_suffix":"4574"} for k,(_,key,_) in FILES.items()}
        r["closure"].update(flat=True,remaining_contracts=0,review_required=False)
        r["margin"].update(account_verified=True,flat=True)
        r["position"].update(actual_positions=0,pending_orders=0,closure_reconciled=True)
        r["lifecycle"].update(chain_verified=True,reopen_replay_verified=True,review_required=False)
        r["research"].update(evaluated=40,errors={},evaluation_failures={})
        return r,{k:"active" for k in TIMERS+ENGINES},t
    def test_baseline(self):
        r=assess(*self.fixture());self.assertTrue(r["diagnostic_ready"]);self.assertFalse(r["autonomous_ready"])
    def test_missing(self):
        r,s,t=self.fixture();del r["margin"];self.assertFalse(assess(r,s,t)["checks"]["wallet_identity"])
    def test_stale(self):
        r,s,t=self.fixture();r["research"]["completed_at"]=t-1801;self.assertFalse(assess(r,s,t)["checks"]["research_available"])
    def test_future(self):
        r,s,t=self.fixture();r["closure"]["observed_at"]=t+1;self.assertFalse(assess(r,s,t)["checks"]["commissioning_closed"])
    def test_review(self):
        r,s,t=self.fixture();r["lifecycle"]["review_required"]=True;self.assertFalse(assess(r,s,t)["checks"]["lifecycle_integrity"])
    def test_wrong_account(self):
        r,s,t=self.fixture();r["margin"]["account_suffix"]="9287";self.assertFalse(assess(r,s,t)["checks"]["wallet_identity"])
    def test_service(self):
        r,s,t=self.fixture();s[TIMERS[0]]="failed";self.assertFalse(assess(r,s,t)["checks"]["all_research_timers_active"])
    def test_research_errors(self):
        r,s,t=self.fixture();r["research"]["evaluation_failures"]={"ValueError":1};self.assertFalse(assess(r,s,t)["checks"]["research_available"])
    def test_no_orders(self):
        r,s,t=self.fixture();r["position"]["pending_orders"]=1;self.assertFalse(assess(r,s,t)["checks"]["no_active_position"])
    def test_enabled_report(self):
        r,s,t=self.fixture();r["research"]["execution_enabled"]=True;self.assertFalse(assess(r,s,t)["checks"]["research_available"])
    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"report.json";publish(p,assess(*self.fixture()));self.assertFalse(read(p)["execution_enabled"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only readiness check only")
    os.umask(0o077);r=run()
    if a.output:publish(a.output,r)
    print(json.dumps(r,allow_nan=False))
