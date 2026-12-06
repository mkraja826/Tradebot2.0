"""Scheduled read-only Options runtime, separate from execution engines.
No order generation, transmission, retry or position adoption.
"""
import argparse,json,os,pathlib,tempfile,time,unittest,subprocess
import demo_broker as b
from exchange_reconcile import Reader
from close_recovery_audit import classify,load_journal
from lifecycle_evidence import Ledger
from margin_evidence import capture as capture_margin
from operational_readiness import assess,FILES,ENGINES,TIMERS,read

ROOT=pathlib.Path("/var/lib")
COMMISSION=ROOT/"recover-options-commission"
LIFECYCLE=ROOT/"recover-options-lifecycle"
OUTPUT=ROOT/"recover-options-monitor"
BLOCKERS=("automated_close_reliability","actual_multi_leg_margin",
          "live_position_quote_provenance","cross_account_exchange_mapping",
          "active_portfolio_restart_recovery","autonomous_execution_runtime",
          "strategy_profitability")

def combine(closure,margin,ledger,snapshot,research,states,now):
    position=dict(account_suffix="4574",observed_at=snapshot["ended"],
        actual_positions=len(snapshot["positions"]),pending_orders=snapshot["open_count"],
        closure_reconciled=closure.get("flat") is True,execution_enabled=False)
    reports=dict(closure=closure,margin=margin,position=position,lifecycle=ledger,research=research)
    result=assess(reports,states,now)
    same=(margin.get("wallet_usd",{}).get("available_balance") is not None and
          b.number(margin["wallet_usd"]["available_balance"])==b.number(snapshot["available_usd"]))
    result["checks"]["wallet_capture_consistent"]=same
    result["failed_checks"]=[k for k,v in result["checks"].items() if not v]
    result["diagnostic_ready"]=not result["failed_checks"]
    return dict(result,mode="scheduled_read_only_monitor",account_suffix="4574",
        available_usd=snapshot["available_usd"],positions=len(snapshot["positions"]),
        pending_orders=snapshot["open_count"],closure_status=closure.get("status"),
        lifecycle_events=ledger.get("events"),lifecycle_review=ledger.get("review_required"),
        account_snapshot_atomic=False,automatic_adoption=False,execution_enabled=False,
        margin_diagnostics={k:margin.get(k) for k in ("explicit_margin_mode","margin_mode_verified",
            "margin_mode_source","portfolio_margin_enabled","main_account_verified","pf_index_symbol",
            "wallet_usd","auto_topup","portfolio_configuration_keys","exchange_multi_leg_margin_verified")},
        autonomous_ready=False)

def service_states():
    states={}
    for unit in TIMERS+ENGINES:
        try:
            p=subprocess.run(["systemctl","is-active",unit],capture_output=True,text=True,timeout=3)
            states[unit]=p.stdout.strip()[:40] or "unknown"
        except (OSError,subprocess.TimeoutExpired):states[unit]="unknown"
    return states

def run():
    creds=b.credentials()
    reader=Reader(creds);account=str(reader._c["account_id"])
    o=load_journal(COMMISSION/"open.sqlite","commission","demo_commission",account)
    c=load_journal(COMMISSION/"close.sqlite","close_request","demo_commission_close",account)
    product=reader.product(o["symbol"])
    if product["id"]!=o["body"]["product_id"]:raise b.BrokerError("contract mismatch")
    snapshot=reader.capture()
    now=int(time.time())
    # Preserve review evidence even if another diagnostic fails.
    ledger=Ledger(LIFECYCLE/"evidence.sqlite",account)
    prior=ledger.recover()
    if not prior["baseline_recorded"]:raise b.BrokerError("commissioning baseline absent")
    lr=ledger.record(snapshot,now)
    if ledger.recover()!=lr:raise b.BrokerError("lifecycle replay mismatch")
    lr=dict(lr,reopen_replay_verified=True)
    closure=classify(account,o,c,snapshot,product["contract_value"])
    margin=capture_margin(b.DemoReadOnly(creds))
    research=read(pathlib.Path(os.environ["CREDENTIALS_DIRECTORY"])/"research-report")
    return combine(closure,margin,lr,snapshot,research,service_states(),int(time.time()))

def publish(path,doc):
    raw=json.dumps(doc,sort_keys=True,allow_nan=False).encode()
    if len(raw)>32768:raise ValueError("report too large")
    fd,tmp=tempfile.mkstemp(prefix=".monitor-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def failed(exc,now):
    # No raw response, secret, or exception message enters the health report.
    return dict(mode="scheduled_read_only_monitor",observed_at=now,
        diagnostic_ready=False,autonomous_ready=False,execution_enabled=False,
        automatic_adoption=False,error_type=type(exc).__name__,
        failed_checks=["capture_failed"],deployment_blockers=list(BLOCKERS))

class Tests(unittest.TestCase):
    def fixture(self):
        t=100000
        c=dict(account_suffix="4574",observed_at=t,flat=True,remaining_contracts=0,review_required=False,status="external_closure_reconciled",execution_enabled=False)
        m=dict(account_suffix="4574",observed_at=t,account_verified=True,flat=True,wallet_usd={"available_balance":"739.33"},execution_enabled=False)
        l=dict(account_suffix="4574",observed_at=t,chain_verified=True,reopen_replay_verified=True,review_required=False,events=3,execution_enabled=False)
        s=dict(ended=t,positions={},open_count=0,available_usd="739.33")
        r=dict(completed_at=t,evaluated=40,errors={},evaluation_failures={},execution_enabled=False)
        return c,m,l,s,r,{k:"active" for k in TIMERS+ENGINES},t
    def test_ready(self):
        r=combine(*self.fixture());self.assertTrue(r["diagnostic_ready"]);self.assertFalse(r["autonomous_ready"])
    def test_balance_drift(self):
        c,m,l,s,r,u,t=self.fixture();s["available_usd"]="700"
        self.assertIn("wallet_capture_consistent",combine(c,m,l,s,r,u,t)["failed_checks"])
    def test_new_position(self):
        c,m,l,s,r,u,t=self.fixture();s["positions"]={"1":1}
        self.assertIn("no_active_position",combine(c,m,l,s,r,u,t)["failed_checks"])
    def test_review(self):
        c,m,l,s,r,u,t=self.fixture();l["review_required"]=True
        self.assertIn("lifecycle_integrity",combine(c,m,l,s,r,u,t)["failed_checks"])
    def test_stale(self):
        c,m,l,s,r,u,t=self.fixture();r["completed_at"]-=1801
        self.assertFalse(combine(c,m,l,s,r,u,t)["diagnostic_ready"])
    def test_failed(self):
        r=failed(ValueError("sensitive"),1);self.assertFalse(r["execution_enabled"]);self.assertNotIn("sensitive",json.dumps(r))
    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"latest.json";publish(p,failed(ValueError(),1));self.assertFalse(json.loads(p.read_text())["diagnostic_ready"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only monitor only")
    os.umask(0o077)
    try:r=run()
    except Exception as e:
        r=failed(e,int(time.time()))
        publish(OUTPUT/"latest.json",r);print(json.dumps(r));raise SystemExit(1)
    publish(OUTPUT/"latest.json",r);print(json.dumps(r,allow_nan=False))
