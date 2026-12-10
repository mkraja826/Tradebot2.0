import unittest,tempfile,pathlib,sqlite3
from contextlib import contextmanager
from gold_control_backend import Backend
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
        with sqlite3.connect(self.path) as db:self.assertIsNone(db.execute("SELECT result FROM gold_control_claims").fetchone()[0])
    def test_all_mutations_fixture(self):
        for action in ("gold_checkpoint","gold_release_deploy","gold_release_rollback","gold_resume"):
            self.assertEqual(self.c.plan(action,C,M,self.state(action))["action"],action)
