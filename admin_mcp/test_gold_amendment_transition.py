import json,unittest
from pathlib import Path
from gold_amendment_transition import plan
from gold_release_switch import render,release_name
from gold_runtime_gate import digest

P=json.loads((Path(__file__).parent/"gold-amendment-policy.candidate.json").read_text())
ROOT=Path("/offline-fixture/releases")
OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]
NEW=P["commit"];NM=P["manifest_sha256"]
class TransitionTests(unittest.TestCase):
    def setup_args(self,rollback=False):
        c,m=(NEW,NM) if rollback else (OLD,OM)
        name=release_name(c)
        g=dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=c,manifest_sha256=m,generation=12,paused=True)
        return dict(root=ROOT,prior_commit=OLD,prior_manifest=OM,candidate_commit=NEW,candidate_manifest=NM,
          direction="rollback" if rollback else "deploy",observed_unit=dict(ActiveState="inactive",SubState="dead",MainPID="0",ControlPID="0",NeedDaemonReload="no",WorkingDirectory=str(ROOT/name)),
          observed_selector=render(ROOT,name,c,m),observed_gate=g,expected_gate_digest=digest(g))
    def test_deploy(self):
        a=self.setup_args();r=plan(**a)
        self.assertEqual(r["target_release"],release_name(NEW))
        self.assertEqual(r["target_gate"]["manifest_sha256"],NM)
        self.assertEqual(r["target_gate"]["generation"],13)
        self.assertTrue(r["target_gate"]["paused"])
        self.assertFalse(r["deployment_authorized"])
        self.assertEqual(r["execution_effect"],"none")
        self.assertEqual(a["observed_gate"]["generation"],12)
    def test_rollback(self):
        r=plan(**self.setup_args(True))
        self.assertEqual(r["target_release"],release_name(OLD))
        self.assertEqual(r["target_gate"]["commit_sha"],OLD)
        self.assertEqual(r["target_gate"]["manifest_sha256"],OM)
        self.assertTrue(r["target_gate"]["paused"])
    def test_reject_bad_state(self):
        for field,value in (("ActiveState","active"),("MainPID","123"),("ControlPID","1"),("NeedDaemonReload","yes"),("WorkingDirectory","/wrong")):
            with self.subTest(field=field):
                a=self.setup_args();a["observed_unit"][field]=value
                with self.assertRaises(PermissionError):plan(**a)
    def test_reject_gate(self):
        for field,value in (("paused",False),("environment","live"),("symbol","BTCUSD"),("commit_sha",NEW),("manifest_sha256",NM),("generation",-1),("generation",2**63-2)):
            with self.subTest(field=field,value=value):
                a=self.setup_args();a["observed_gate"][field]=value
                a["expected_gate_digest"]=digest(a["observed_gate"])
                with self.assertRaises(PermissionError):plan(**a)
    def test_stale_digest(self):
        a=self.setup_args();a["expected_gate_digest"]="0"*64
        with self.assertRaises(PermissionError):plan(**a)
    def test_wrong_selector(self):
        a=self.setup_args();a["observed_selector"]=b"wrong"
        with self.assertRaises(PermissionError):plan(**a)
    def test_bad_identity(self):
        a=self.setup_args();a["candidate_commit"]=OLD
        with self.assertRaises(ValueError):plan(**a)
    def test_bad_direction(self):
        a=self.setup_args();a["direction"]="resume"
        with self.assertRaises(ValueError):plan(**a)
