"""Read-only readiness supplement tests; no live broker or production auth."""
import unittest,tempfile,sqlite3,json
from pathlib import Path
from contextlib import closing
from dataclasses import asdict,replace
from types import SimpleNamespace
from research.gold_v23 import operational_readiness as op,release_candidate as rc,release_runtime as rr
from research.gold_v23.arbitration import FAMILIES
from test_historical_backtest import bar,fixture_bars
from test_independent_strategy_matrix import scenarios
from test_integration import Adapter
from test_strategy_control import ExistingAPI,Base
ROOT=Path(__file__).resolve().parents[3]

class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.scope=dict(environment="delta_india_demo",symbol="XAUTUSD",source="fixture")
        self.data=rr.load_config(ROOT/rc.ROOT/"release_config.example.json")
    def archive(self,times):
        p=self.root/"archive.sqlite"
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("CREATE TABLE samples(symbol,series,stamp,payload)")
            for t in times:
                x=asdict(bar(t,100));x.pop("prints");x["time"]=x.pop("start")
                db.execute("INSERT INTO samples VALUES(?,?,?,?)",("XAUTUSD","candle:5m",t,json.dumps(x)))
        return p
    def test_complete_only_and_readonly(self):
        p=self.archive((300,600,900));before=p.read_bytes()
        r=op.read_completed(p,start=300,now=1050,**self.scope)
        self.assertEqual([x["bar"]["start"] for x in r["observations"]],[300,600])
        self.assertEqual(r["next_start"],900);self.assertEqual(r["observations"][0]["observed_at"],1050)
        self.assertFalse(r["origin_availability_verified"]);self.assertFalse(r["trade_tape_verified"])
        self.assertEqual(before,p.read_bytes())
    def test_gap_prefix_and_retry_cursor(self):
        p=self.archive((300,900))
        r=op.read_completed(p,start=300,now=1200,**self.scope)
        self.assertEqual(r["status"],"partial");self.assertEqual(r["next_start"],600)
        self.assertEqual(len(r["observations"]),1)
        self.assertEqual(r["warnings"][0]["code"],"missing_or_duplicate_interval")
    def test_duplicate_interval_not_admitted(self):
        p=self.archive((300,600,600,900))
        r=op.read_completed(p,start=300,now=1200,**self.scope)
        self.assertEqual(len(r["observations"]),1);self.assertEqual(r["next_start"],600)
    def test_invalid_payload_warning(self):
        p=self.archive((300,600))
        with closing(sqlite3.connect(p)) as db,db:db.execute("UPDATE samples SET payload='{}' WHERE stamp=600")
        r=op.read_completed(p,start=300,now=900,**self.scope)
        self.assertEqual(r["warnings"][0]["code"],"malformed_archive_row")
        self.assertEqual(r["next_start"],600)
    def test_bounded_scope_freshness(self):
        p=self.archive((300,600))
        r=op.read_completed(p,start=300,now=3000,max_bars=1,**self.scope)
        self.assertEqual(r["next_start"],600)
        self.assertIn("archive_freshness_unconfirmed",[w["code"] for w in r["warnings"]])
        for kw in (dict(environment="live"),dict(symbol="BTCUSD"),dict(max_bars=2881),dict(start=301)):
            with self.assertRaises(ValueError):op.read_completed(p,**(dict(start=300,now=3000)|self.scope|kw))
        r=op.read_completed(self.root/"missing.sqlite",start=300,now=900,**self.scope)
        self.assertEqual(r["status"],"partial");self.assertFalse((self.root/"missing.sqlite").exists())
    def journals(self,match=True):
        e=self.root/"episodes.sqlite";o=self.root/"orders.sqlite"
        for p,account in ((e,"fixture"),(o,"fixture" if match else "other")):
            with closing(sqlite3.connect(p)) as db,db:
                db.execute("CREATE TABLE gold_v2_runtime_owner(singleton,account_id)")
                db.execute("INSERT INTO gold_v2_runtime_owner VALUES(1,?)",(account,))
                if p==e:
                    db.execute("CREATE TABLE gold_v2_episodes(client_id)")
                    db.execute("CREATE TABLE gold_v2_episode_observations(client_id,result)")
                    db.execute("INSERT INTO gold_v2_episodes VALUES('x'),('y')")
                    db.execute("INSERT INTO gold_v2_episode_observations VALUES('x',?),('x',?),('y',?)",
                        tuple(json.dumps(dict(status=k)) for k in ("holding","closed","flat_attribution_unverified")))
        return e,o
    def test_journal_owner_evidence_is_not_broker_proof(self):
        e,o=self.journals();before=(e.read_bytes(),o.read_bytes())
        r=op.journal_ownership(e,o)
        self.assertTrue(r["owner_records_match"]);self.assertFalse(r["position_verified"])
        self.assertEqual(r["latest_status_counts"],{"closed":1,"flat_attribution_unverified":1})
        self.assertEqual(before,(e.read_bytes(),o.read_bytes()))
        self.assertNotIn("fixture",json.dumps(r))
    def test_journal_disagreement(self):
        e,o=self.journals(False);r=op.journal_ownership(e,o)
        self.assertFalse(r["owner_records_match"])
        self.assertIn("journal_account_mismatch",[w["code"] for w in r["warnings"]])
    def test_compare_position_not_authorization(self):
        a=op.PositionEvidence("fixture","delta_india_demo","XAUTUSD",1000,1,10,"entry",FAMILIES[0],"v")
        b=replace(a,family=None,version=None)
        def compare(x,y):return op.compare_ownership(x,y,account_id="fixture",now=1001)
        r=compare(a,b)
        self.assertEqual(r["status"],"matching_supplied_evidence")
        self.assertFalse(r["independently_verified"]);self.assertFalse(r["authorizes_execution"])
        for x,y in ((a,None),(a,replace(b,contracts=11)),(a,replace(b,observed_at=900)),
                    (replace(a,family=None),b),(a,replace(b,environment="live"))):
            self.assertEqual(compare(x,y)["status"],"unconfirmed")
        flat=replace(b,side=0,contracts=0,entry_id=None)
        self.assertEqual(compare(flat,flat)["status"],"matching_supplied_evidence")
        self.assertEqual(compare(flat,None)["status"],"unconfirmed")
    def test_auth_contract_no_missing_pin_fallback(self):
        self.assertEqual(op.auth_contract(ExistingAPI())["status"],"compatible")
        self.assertFalse(op.auth_contract(ExistingAPI())["actual_session_verified"])
        a=SimpleNamespace(authorize=lambda *_:True,session_authorized=None,maintenance=SimpleNamespace(authorize=lambda *_:True))
        self.assertEqual(op.auth_contract(a)["status"],"unconfirmed")
        with self.assertRaises(ValueError):op.mount_rehearsal(None,Base,a)
    def test_restore_check_preserves_source_and_open_owner(self):
        case=next(scenarios())
        data=self.data|{"initial_modes":{k:"enabled" for k in FAMILIES}}
        src=self.root/"v23-integration-source";dst=self.root/"v23-integration-restored"
        factory=lambda:Adapter(case)
        s=rr.make_runtime(src,data,adapter_factory=factory)
        p,rows=fixture_bars(case)
        s.ingest(rows[0],observed_at=rows[0].end)
        b=bar(rows[1].start,p.entry);s.ingest(b,observed_at=b.end)
        self.assertTrue(any(v["open_position"] for v in s.engines["shared"].report()["strategies"]))
        r=op.restore_check(src,dst,data,quiescent=True,adapter_factory=factory)
        self.assertEqual(r["status"],"matched");self.assertTrue(r["source_unchanged"])
        self.assertFalse(r["operational_rollback_verified"])
        with self.assertRaises(ValueError):op.restore_check(src,self.root/"v23-integration-other",data)
    def test_signing_statement_exact_rc_and_addon(self):
        # M30 identifies the historical immutable RC.1, not the evolving
        # operational release. Reconstruct its exact original payload using
        # pinned, hash-checked sources for files changed since RC.1.
        frozen=self.root/"historical-rc1";frozen.mkdir()
        fixture=json.loads((ROOT/rc.ROOT/"tests/fixtures/rc1_backtest_features.json").read_bytes())
        historical=json.loads((ROOT/rc.MANIFEST).read_bytes())
        sources=json.loads((ROOT/rc.ROOT/"tests/fixtures/rc1_before_v104.json").read_bytes())
        self.assertEqual(set(sources),{rc.ROOT+n+".py" for n in ("arbitration","historical_backtest","macro_intelligence")})
        sources[fixture["path"]]=fixture["source"]
        from hashlib import sha256
        self.assertEqual(sha256((ROOT/rc.MANIFEST).read_bytes()).hexdigest(),op.RC_MANIFEST_SHA)
        for item in historical["files"]:
            rel=item["path"]
            raw=sources[rel].encode() if rel in sources else (ROOT/rel).read_bytes()
            self.assertEqual((len(raw),sha256(raw).hexdigest()),(item["bytes"],item["sha256"]),rel)
            target=frozen/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
        p=self.root/"rc.zip";r=rc.build(frozen,p)
        self.assertEqual(r["bundle_sha256"],op.RC_SHA)
        a=op.signing_statement(ROOT,p);b=op.signing_statement(ROOT,p)
        self.assertEqual(a,b);self.assertEqual(len(a["statement"]["readiness_files"]),3)
        self.assertFalse(a["statement"]["deployment_authorized"])
        self.assertFalse(a["statement"]["independent_signature_verified"])
        bad=self.root/"bad.zip";bad.write_bytes(b"invalid")
        with self.assertRaises(ValueError):op.signing_statement(ROOT,bad)
