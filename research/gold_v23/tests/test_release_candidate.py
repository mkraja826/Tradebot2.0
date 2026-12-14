"""M29 release, observation boundary and quiescent migration acceptance."""
import unittest,tempfile,json,sqlite3,zipfile
from pathlib import Path
from dataclasses import asdict,replace
from contextlib import closing
from hashlib import sha256
from research.gold_v23 import release_candidate as rc,release_runtime as rr
from research.gold_v23 import historical_backtest as bt,strategy_memory as sm
from test_independent_strategy_matrix import scenarios
from test_historical_backtest import fixture_bars,bar
from test_integration import Adapter

ROOT=Path(__file__).resolve().parents[3]

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.data=rr.load_config(ROOT/rc.ROOT/"release_config.example.json")
        self.case=next(scenarios())
    def data_enabled(self):
        return self.data|{"initial_modes":{k:"enabled" for k in bt.FAMILIES}}
    def runtime(self,name="source",data=None):
        return rr.make_runtime(self.root/("v23-integration-"+name),data or self.data_enabled(),
            adapter_factory=lambda:Adapter(self.case))
    def envelope(self,b,**kw):
        return dict(environment="delta_india_demo",symbol="XAUTUSD",source=self.data["source"],
            observed_at=b.end,bar=asdict(b))|kw
    def test_config_exact_scope_and_explicit_modes(self):
        c=rr.config_value(self.data);self.assertEqual(c.history_bars,720)
        self.assertTrue(all(v=="shadow" for v in self.data["initial_modes"].values()))
        for data in (self.data|{"order_submission":True},self.data|{"order_submission":0},
            self.data|{"release":"other"},self.data|{"unexpected":1},self.data|{"mode":"live"},
            self.data|{"initial_modes":{}},self.data|{"model":self.data["model"]|{"environment":"live"}},
            self.data|{"model":self.data["model"]|{"symbol":"BTCUSD"}},
            self.data|{"model":self.data["model"]|{"history_bars":64}},
            self.data|{"model":self.data["model"]|{"risk_fraction":float("nan")}}):
            with self.assertRaises(ValueError):rr.config_value(data)
    def test_duplicate_and_nonfinite_json(self):
        for raw in ('{"a":1,"a":2}','{"a":NaN}','{"a":Infinity}'):
            with self.assertRaises(ValueError):rr.parse(raw)
        with self.assertRaises(ValueError):rr.parse("x"*100,limit=10)
    def test_forward_observation_scope_time_and_tape(self):
        b=bar(7200,100)
        data=self.envelope(b)
        x,at,macro,w=rr.observation(data,source=self.data["source"],now=b.end)
        self.assertEqual(x,b);self.assertEqual(at,b.end);self.assertIsNone(macro);self.assertFalse(w)
        for bad in (data|{"environment":"live"},data|{"symbol":"BTCUSD"},data|{"source":"other"},
                    data|{"observed_at":b.end-1},data|{"observed_at":b.end+1},
                    data|{"bar":data["bar"]|{"low":200}},
                    data|{"bar":data["bar"]|{"prints":[dict(timestamp=b.end,price=100,units=1)]}}):
            with self.assertRaises(ValueError):rr.observation(bad,source=self.data["source"],now=b.end)
        good=data|{"bar":data["bar"]|{"prints":[dict(timestamp=b.start+1,price=100,units=1)]}}
        self.assertEqual(len(rr.observation(good,source=self.data["source"],now=b.end)[0].prints),1)
    def test_macro_malformed_warning_and_causal_snapshot(self):
        b=bar(7200,100);data=self.envelope(b,macro={"as_of":b.end+300})
        _,_,macro,w=rr.observation(data,source=self.data["source"],now=b.end)
        self.assertIsNone(macro);self.assertEqual(w[0]["severity"],"warning")
        data["macro"]={"as_of":b.end,"dxy":{"prior":{"value":100,"observed_at":b.end-3600,"available_at":b.end-3600},
                       "current":{"value":99.75,"observed_at":b.end,"available_at":b.end},"source":"fixture"},"events":[]}
        _,_,macro,w=rr.observation(data,source=self.data["source"],now=b.end)
        self.assertFalse(w);self.assertEqual(macro.dxy.current.value,99.75)
    def test_forward_adapter_lifecycle_and_gap_warning(self):
        data=self.data_enabled()|{"mode":"forward_observation"}
        s=self.runtime(data=data)
        _,rows=fixture_bars(self.case)
        adapter=rr.ForwardInput(s,clock=lambda:rows[-1].end+300)
        self.assertEqual(adapter.ingest(json.dumps(self.envelope(rows[0])))["status"],"observed")
        gap=replace(rows[1],start=rows[1].start+300)
        self.assertEqual(adapter.ingest(json.dumps(self.envelope(gap)))["status"],"not_processed")
        self.assertEqual(adapter.ingest(json.dumps(self.envelope(rows[1])))["status"],"observed")
        for lane in rr.LANES:
            report=s.engines[lane].report()
            self.assertEqual(sum(x["trades"] for x in report["strategies"]),1)
        self.assertEqual(adapter.ingest("{}")["status"],"not_processed")
        self.assertEqual(adapter.ingest(json.dumps(self.envelope(rows[1])))["status"],"observed")
        self.assertFalse(s.engines["shared"].report()["broker_verified"])
    def test_archive_readonly_batch_and_resume_boundary(self):
        _,rows=fixture_bars(self.case)
        p=self.root/"source.sqlite"
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("CREATE TABLE samples(symbol,series,stamp,payload)")
            for b in rows:
                x=asdict(b);x.pop("prints");x["time"]=x.pop("start")
                db.execute("INSERT INTO samples VALUES(?,?,?,?)",("XAUTUSD","candle:5m",b.start,json.dumps(x)))
        before=p.read_bytes();s=self.runtime()
        for b in rows:
            r=rr.archive_batch(s,p,start=b.start,end=b.end,as_of=b.end)
            self.assertEqual((r["status"],r["processed"],r["next_start"]),("completed",1,b.end))
        self.assertEqual(p.read_bytes(),before)
        self.assertEqual(sum(x["trades"] for x in s.engines["shared"].report()["strategies"]),1)
        with self.assertRaises(ValueError):rr.archive_batch(s,p,start=300,end=300+300*2881,as_of=99999999)
        with self.assertRaises(ValueError):rr.ForwardInput(s)
    def test_default_shadow_modes_never_select_shared(self):
        s=self.runtime(data=self.data)
        _,rows=fixture_bars(self.case)
        s.ingest(rows[0],observed_at=rows[0].end)
        self.assertFalse(s.engines["shared"].report()["integration"]["selected"])
        self.assertTrue(s.engines["independent"].report()["integration"]["selected"])
    def test_restore_open_owner_policy_and_learning(self):
        s=self.runtime()
        p,rows=fixture_bars(self.case);t=rows[1].start
        s.ingest(rows[0],observed_at=rows[0].end)
        s.ingest(bar(t,p.entry),observed_at=t+300)
        s.registry.change(self.case.module.FAMILY,"disabled",80,expected_revision=0,actor="fixture")
        before={name:(s.root/name).read_bytes() for name in rr.DATABASES}
        dst=self.root/"v23-integration-restored"
        x=rr.restore_rehearsal(s.root,dst,self.data_enabled(),quiescent=True,adapter_factory=lambda:Adapter(self.case))
        self.assertEqual(s.registry.history(),x.registry.history())
        for lane in rr.LANES:self.assertEqual(s.engines[lane].report(),x.engines[lane].report())
        self.assertEqual(before,{name:(s.root/name).read_bytes() for name in rr.DATABASES})
        close=bar(t+300,p.entry,p.target,p.entry,p.target)
        r=x.ingest(close,observed_at=close.end)
        self.assertTrue(all(v["status"]=="processed" for v in r["lanes"].values()))
        for lane in rr.LANES:
            self.assertEqual(sum(v["trades"] for v in x.engines[lane].report()["strategies"]),1)
            with sm.Ledger(x.ledgers[lane],**x.scope) as ledger:self.assertEqual(len(ledger.recover_memory(as_of=close.end).reviews),1)
        copy=self.root/"v23-integration-restored2"
        y=rr.restore_rehearsal(x.root,copy,self.data_enabled(),quiescent=True,adapter_factory=lambda:Adapter(self.case))
        for lane in rr.LANES:
            self.assertEqual(y.engines[lane].report(),x.engines[lane].report())
            self.assertIsNone(y.projection_warning(lane))
        self.assertEqual(before,{name:(s.root/name).read_bytes() for name in rr.DATABASES})
    def test_restore_requires_quiescence_new_path_scope(self):
        s=self.runtime()
        dst=self.root/"v23-integration-restored"
        for source,target,data,q in ((s.root,dst,self.data_enabled(),False),
                (s.root,s.root,self.data_enabled(),True),
                (s.root,dst,self.data_enabled()|{"account_id":"other"},True),
                (s.root,s.root/"v23-integration-nested",self.data_enabled(),True)):
            with self.assertRaises(ValueError):rr.restore_rehearsal(source,target,data,quiescent=q)
        self.assertFalse(dst.exists())
    def test_storage_advisory_budget(self):
        x=rr.storage_plan(self.root,reserve_bytes=10**18)
        self.assertTrue(any(w["code"]=="storage_budget_low" for w in x["warnings"]))
        self.assertEqual(x["execution_effect"],"none");self.assertFalse(x["growth_guaranteed"])
        with self.assertRaises(ValueError):rr.storage_plan(self.root,days=-1)
    def test_deterministic_bundle_and_manifest(self):
        a=self.root/"a.zip";b=self.root/"b.zip"
        x=rc.build(ROOT,a);y=rc.build(ROOT,b)
        self.assertEqual(x,y);self.assertEqual(a.read_bytes(),b.read_bytes())
        self.assertEqual(rc.verify(a,expected_sha256=x["bundle_sha256"])["files"],len(rc.PATHS))
        with zipfile.ZipFile(a) as z:
            self.assertEqual(set(z.namelist()),set(rc.PATHS)|{rc.MANIFEST})
            m=json.loads(z.read(rc.MANIFEST))
            self.assertFalse(m["order_submission"]);self.assertEqual(len(m["strategies"]),6)
            self.assertTrue(all(not n.endswith(".sqlite") for n in z.namelist()))
        with self.assertRaises(FileExistsError):rc.build(ROOT,a)
    def test_bundle_tamper_and_expected_digest(self):
        a=self.root/"a.zip";x=rc.build(ROOT,a)
        with self.assertRaises(ValueError):rc.verify(a,expected_sha256="0"*64)
        b=self.root/"b.zip"
        with zipfile.ZipFile(a) as src,zipfile.ZipFile(b,"x") as dst:
            for info in src.infolist():
                raw=src.read(info.filename)
                if info.filename==rc.ROOT+"contracts.py":raw+=b"\n# tampered\n"
                dst.writestr(info,raw)
        with self.assertRaises(ValueError):rc.verify(b,expected_sha256=sha256(b.read_bytes()).hexdigest())
        with zipfile.ZipFile(a,"a") as z:z.writestr("../unexpected",b"x")
        with self.assertRaises(ValueError):rc.verify(a,expected_sha256=sha256(a.read_bytes()).hexdigest())
    def test_dependency_preflight(self):
        x=rc.dependencies();self.assertEqual(x["external_python_packages"],[])
        self.assertEqual(x["timezone_data"],"available")
