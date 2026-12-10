import unittest,tempfile,pathlib,sqlite3
from contextlib import contextmanager,closing
from unittest.mock import patch
from admin_operation_spec import digest
from gold_control_backend import Backend,verify_host_claim
from gold_control_client import Control,CHECKS,EFFECTS,binding
C="a"*40;M="b"*64;R="c"*64;F="d"*64
class Fixture:
    def __init__(self):self.evidence="e"*64;self.ok=True;self.count=0;self.fail=False;self.locked=False
    def observe(self,e):
        return {"checks":{k:self.ok for k in CHECKS[e["action"]]},"evidence_digest":self.evidence}
    @contextmanager
    def exclusive(self,e):
        self.locked=True
        try:yield
        finally:self.locked=False
    def apply(self,e,**kw):
        assert self.locked
        self.count+=1
        if self.fail:raise RuntimeError("unknown fixture effect")
        return {"execution_effect":EFFECTS[e["action"]],"postcondition_verified":True}
class Tests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.path=pathlib.Path(self.t.name)/"fixture.sqlite"
        self.adapter=Fixture();self.authorized=True
        self.b=Backend(self.adapter,self.path,claim=lambda *args:self.authorized,clock=lambda:100)
        self.b.initialize()
        self.c=Control(call=lambda method,**fields:self.b.dispatch(dict(method=method,**fields),peer_uid=0),clock=lambda:100)
    def tearDown(self):self.t.cleanup()
    def state(self,action="gold_entry_pause"):
        return self.c.observe(action,C,M)["state_digest"]
    def execute(self,s,action="gold_entry_pause"):
        return self.c.execute(action,C,M,s,request_id=R,fingerprint=F)
    def test_observation_not_authority(self):
        r=self.c.observe("gold_reconcile",C,M);self.assertFalse(r["operation_authorized"])
    def test_nonroot_rejected(self):
        with self.assertRaises(PermissionError):self.b.dispatch(dict(binding("gold_reconcile",C,M),method="observe"),peer_uid=1000)
    def test_unknown_fields(self):
        with self.assertRaises(ValueError):self.b.dispatch(dict(binding("gold_reconcile",C,M),method="observe",checks={}),peer_uid=0)
    def test_host_claim_required(self):
        s=self.state();self.authorized=False
        with self.assertRaises(PermissionError):self.execute(s)
        self.assertEqual(self.adapter.count,0)
    def test_stale_state(self):
        s=self.state();self.adapter.evidence="f"*64
        with self.assertRaises(PermissionError):self.execute(s)
        self.assertEqual(self.adapter.count,0)
    def test_false_prerequisite(self):
        self.adapter.ok=False
        with self.assertRaises(PermissionError):self.execute(self.state())
    def test_success_and_replay_rejection(self):
        s=self.state();self.assertTrue(self.execute(s)["postcondition_verified"])
        with self.assertRaises(sqlite3.IntegrityError):self.execute(s)
        self.assertEqual(self.adapter.count,1)
    def test_uncertain_effect_not_replayed(self):
        s=self.state();self.adapter.fail=True
        with self.assertRaises(RuntimeError):self.execute(s)
        with self.assertRaises(sqlite3.IntegrityError):self.execute(s)
        self.assertEqual(self.adapter.count,1)
        with closing(sqlite3.connect(self.path)) as db:self.assertIsNone(db.execute("SELECT result FROM gold_control_claims").fetchone()[0])
    def test_all_mutations_fixture(self):
        for action in ("gold_checkpoint","gold_release_deploy","gold_release_rollback","gold_resume"):
            self.assertEqual(self.c.plan(action,C,M,self.state(action))["action"],action)

class ExactClaimTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.path=pathlib.Path(self.t.name)/"host.sqlite"
        self.action="gold_entry_pause"
        self.args=dict(commit_sha=C,manifest_sha256=M,state_digest="e"*64)
        self.patch=patch("gold_control_backend.trusted",side_effect=pathlib.Path)
        self.patch.start();self.addCleanup(self.patch.stop)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE claims(request_id TEXT PRIMARY KEY,fingerprint TEXT,operation TEXT,claimed_at INTEGER,result TEXT,completed_at INTEGER,operator TEXT,arguments_digest TEXT)")
            db.execute("INSERT INTO claims VALUES(?,?,?,?,NULL,NULL,?,?)",(R,F,self.action,100,"operator",digest(dict(operation=self.action,arguments=self.args))))
            db.commit()
    def check(self,args=None,action=None,now=100):
        return verify_host_claim(R,F,action or self.action,self.args if args is None else args,ledger=self.path,clock=lambda:now)
    def test_exact_claim(self):self.assertTrue(self.check())
    def test_changed_commit(self):self.assertFalse(self.check(dict(self.args,commit_sha="f"*40)))
    def test_changed_manifest(self):self.assertFalse(self.check(dict(self.args,manifest_sha256="f"*64)))
    def test_changed_state(self):self.assertFalse(self.check(dict(self.args,state_digest="f"*64)))
    def test_wrong_operation(self):self.assertFalse(self.check(action="gold_resume"))
    def test_legacy_claim_no_binding(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE claims SET arguments_digest=NULL");db.commit()
        self.assertFalse(self.check())
    def test_legacy_schema(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("ALTER TABLE claims DROP COLUMN arguments_digest");db.commit()
        self.assertFalse(self.check())
    def test_completed_claim(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE claims SET result='{}',completed_at=100");db.commit()
        self.assertFalse(self.check())
    def test_expired_claim(self):self.assertFalse(self.check(now=221))
    def test_missing_operator(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE claims SET operator=NULL");db.commit()
        self.assertFalse(self.check())
    def test_backend_rejects_changed_arguments_before_effect(self):
        adapter=Fixture()
        backend=Backend(adapter,self.path.parent/"backend.sqlite",
                        claim=lambda rid,fp,action,args:verify_host_claim(rid,fp,action,args,ledger=self.path,clock=lambda:100),
                        clock=lambda:100)
        backend.initialize()
        client=Control(call=lambda method,**fields:backend.dispatch(dict(method=method,**fields),peer_uid=0),clock=lambda:100)
        observed=client.observe(self.action,C,M)
        with self.assertRaises(PermissionError):
            client.execute(self.action,C,M,observed["state_digest"],request_id=R,fingerprint=F)
        self.assertEqual(adapter.count,0)
