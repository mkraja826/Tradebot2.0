"""Read-only, sanitized Options dashboard evidence. No broker dependency."""
import argparse,json,math,os,tempfile,time,unittest
from pathlib import Path
ROOT=Path("/var/lib")
DEST=ROOT/"recover-options-dashboard"/"evidence.json"
SOURCES={"qa":("recover-options-qa","observed_at",300),
         "performance":("recover-options-performance","generated_at",5400),
         "research":("recover-options-unified","completed_at",1800)}
STRATEGIES=("iron_condor","iron_butterfly","bull_put_credit","bear_call_credit","bull_call_debit","bear_put_debit","long_straddle","long_strangle")
REGIMES=("breakout_up","breakout_down","reversal_candidate","volatile","trend_up","trend_down","compression","range","uncertain")
def finite(v):return v if type(v) in (int,float) and math.isfinite(v) else None
def read(path,limit=262144):
    with open(path,"rb") as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError("oversize")
    d=json.loads(raw)
    if not isinstance(d,dict):raise ValueError("schema")
    return d
def valid_stamp(d,key,now,age):
    t=finite(d.get(key))
    return t if t is not None and 0<=now-t<=age and d.get("execution_enabled") is False else None
def counts(d):
    keys=("observations","settled","pending","overdue","distinct_asset_expiries")
    out={k:d.get(k) if type(d.get(k)) is int and 0<=d[k]<=20000 else None for k in keys}
    if out["observations"] is None or out["settled"] is None or out["pending"] is None or out["observations"]!=out["settled"]+out["pending"]:raise ValueError("counts")
    for k in ("hypothetical_win_rate","profit_factor","mean_hypothetical_pnl"):
        out[k]=finite(d.get(k)) if out["settled"] else None
    if out["hypothetical_win_rate"] is not None and not 0<=out["hypothetical_win_rate"]<=1:raise ValueError("rate")
    return out
def sanitize(reports,now):
    result=dict(schema=1,mode="options_dashboard_evidence",generated_at=now,execution_enabled=False,autonomous_ready=False,actual_profitability_verified=False,qa=None,performance=None,research=None)
    q=reports.get("qa",{})
    t=valid_stamp(q,"observed_at",now,300)
    if t is not None and q.get("mode")=="sanitized_read_only_options_QA" and q.get("account_suffix")=="4574" and q.get("autonomous_ready") is False:
        mt=finite(q.get("margin_ws_observed_at"))
        mode=q.get("explicit_margin_mode") if q.get("explicit_margin_mode") in ("portfolio","isolated","cross") else None
        if q.get("margin_mode_source")=="authenticated_ws_flat_observation" and (mt is None or not 0<=now-mt<=86400):mode=None
        blockers=q.get("blockers") or {}
        result["qa"]=dict(observed_at=t,diagnostic_ready=q.get("diagnostic_ready") is True,account_mapping_verified=q.get("account_mapping_verified") is True,margin_mode=mode,margin_observed_at=mt,actual_multi_leg_margin_verified=False,blockers={k:blockers[k]["status"] for k in ("B1","B2","B3","B4","B5","B6","B7") if isinstance(blockers.get(k),dict) and blockers[k].get("status") in ("PARTIAL","BLOCKED")})
    p=reports.get("performance",{})
    t=valid_stamp(p,"generated_at",now,5400)
    if t is not None and p.get("mode")=="hypothetical_expiry_research" and p.get("actual_profitability_verified") is False:
        try:result["performance"]=dict(observed_at=t,overall=counts(p["overall"]),by_strategy={s:counts(p["by_strategy"][s]) for s in STRATEGIES},calibrated=p.get("calibrated") is True)
        except (KeyError,ValueError,TypeError):pass
    r=reports.get("research",{})
    t=valid_stamp(r,"completed_at",now,1800)
    if t is not None and r.get("mode")=="unified_public_research":
        markets={}
        for a in ("BTC","ETH"):
            m=r.get("market",{}).get(a,{})
            if isinstance(m,dict) and m.get("regime") in REGIMES:markets[a]=dict(regime=m["regime"],**{k:finite(m.get(k)) for k in ("forecast24","rv24","rv168","return24","vol_ratio")})
        result["research"]=dict(observed_at=t,market=markets,**{k:finite(r.get(k)) for k in ("evaluated","eligible_quotes","volatility_expiry_groups")})
    return result
def build(now=None,root=ROOT):
    now=int(time.time()) if now is None else now
    reports={}
    for name,(folder,_,_) in SOURCES.items():
        try:reports[name]=read(root/folder/"latest.json")
        except (OSError,ValueError,TypeError):pass
    return sanitize(reports,now)
def read_evidence(path=DEST,now=None):
    now=int(time.time()) if now is None else now
    try:
        d=read(path,65536)
        if d.get("schema")!=1 or d.get("mode")!="options_dashboard_evidence" or valid_stamp(d,"generated_at",now,300) is None or d.get("autonomous_ready") is not False or d.get("actual_profitability_verified") is not False:raise ValueError("schema or stale")
        # Enforce source expiry again at request time; published fields are allowlisted.
        for k,(_,_,age) in SOURCES.items():
            r=d.get(k)
            if not isinstance(r,dict) or finite(r.get("observed_at")) is None or not 0<=now-r["observed_at"]<=age:d[k]=None
        q=d.get("qa")
        if q and q.get("margin_mode")=="portfolio":
            t=finite(q.get("margin_observed_at"))
            if t is not None and not 0<=now-t<=86400:q["margin_mode"]=None
        return d
    except (OSError,ValueError,TypeError,AttributeError):return None
def publish(doc,path,gid):
    if type(gid) is not int or gid<=0:raise ValueError("group required")
    data=json.dumps(doc,allow_nan=False,separators=(",",":")).encode()
    if len(data)>65536:raise ValueError("size")
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".evidence-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fsync(f.fileno());os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),0o640)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
class Tests(unittest.TestCase):
    def fixture(self):
        m=dict(observations=1,settled=0,pending=1,profit_factor=99)
        return dict(qa=dict(mode="sanitized_read_only_options_QA",account_suffix="4574",observed_at=100,execution_enabled=False,autonomous_ready=False,explicit_margin_mode="portfolio",margin_mode_source="authenticated_ws_flat_observation",margin_ws_observed_at=99,api_secret="DO_NOT_EXPORT"),performance=dict(mode="hypothetical_expiry_research",generated_at=100,execution_enabled=False,actual_profitability_verified=False,overall=m,by_strategy={s:m for s in STRATEGIES}),research=dict(mode="unified_public_research",completed_at=100,execution_enabled=False,market={"BTC":{"regime":"range","forecast24":.65}}))
    def test_available(self):
        d=sanitize(self.fixture(),100);self.assertEqual(d["qa"]["margin_mode"],"portfolio");self.assertEqual(len(d["performance"]["by_strategy"]),8);self.assertEqual(d["research"]["market"]["BTC"]["forecast24"],.65)
    def test_no_secrets(self):self.assertNotIn("DO_NOT_EXPORT",json.dumps(sanitize(self.fixture(),100)))
    def test_pending(self):self.assertIsNone(sanitize(self.fixture(),100)["performance"]["overall"]["profit_factor"])
    def test_stale(self):self.assertIsNone(sanitize(self.fixture(),401)["qa"])
    def test_future(self):self.assertIsNone(sanitize(self.fixture(),99)["qa"])
    def test_bad_counts(self):
        f=self.fixture();f["performance"]["overall"]["pending"]=2;self.assertIsNone(sanitize(f,100)["performance"])
    def test_execution_flag(self):
        f=self.fixture();f["qa"]["execution_enabled"]=True;self.assertIsNone(sanitize(f,100)["qa"])
    def test_read_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"evidence.json";p.write_text(json.dumps(sanitize(self.fixture(),100)));self.assertIsNotNone(read_evidence(p,100));self.assertIsNone(read_evidence(p,401))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--publish",action="store_true");p.add_argument("--gid",type=int);a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.publish:p.error("read-only export only")
    doc=build();publish(doc,DEST,a.gid)
    print(json.dumps({k:doc[k] is not None for k in SOURCES}))
