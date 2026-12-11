import hashlib,os,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from gold_control_backend import RuntimeAdapter
from gold_control_client import binding
from gold_runtime_gate import EntryGate,canonical
from gold_release_switch import release_name
import test_gold_operational_checkpoint as cp
import test_gold_amendment_backend_readonly as backend
P=backend.P
C=P["commit"];M=P["manifest_sha256"];OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]

class StoppedPreflightTests(unittest.TestCase):
    def setUp(self):
        self.b=backend.AmendmentBackendTests();self.b.setUp();self.addCleanup(self.b.doCleanups)
        self.c=cp.OperationalCheckpointTests();self.c.setUp();self.addCleanup(self.c.doCleanups)
        a=self.a=self.b.a;f=self.c.fixture
        self.c.adapter.commit=C;self.c.adapter.manifest=M
        state=self.c.client.observe("gold_checkpoint",C,M)
        assert state["status"]=="observed",state
        self.c.client.execute("gold_checkpoint",C,M,state["state_digest"],request_id=cp.R,fingerprint="f"*64)
        a.account=self.c.adapter.account;a.clock=self.c.adapter.clock
        a.source=f.src;a.destination=f.dest;a.ledger=self.c.backend.ledger
        a.held=self.c.adapter.held;a.journals=self.c.adapter.journals
        # Exercise the real evidence predicate on the lightweight adapter fixture.
        a.maintenance_evidence=lambda raw:RuntimeAdapter.maintenance_evidence(a,raw)
        a.scope=lambda expected:self.c.adapter.scope(expected)
        a.selector_state=lambda:RuntimeAdapter.selector_state(a)
        a.review=SimpleNamespace(inspect=lambda base:dict(independent_review_verified=True,deployment_authorized=False,execution_effect="none",review_sha256="a"*64))
        a.review_report=lambda release:RuntimeAdapter.review_report(a,release)
        g=self.b.f.root/"gate";g.mkdir();(g/"entry.lock").touch()
        self.gate=EntryGate(C,M,root=g,owner=os.geteuid(),trust_root=lambda p:p)
        a.runtime.gate=self.gate
        self.set_gate(OLD,OM)
        self.session=dict(initialized=True,symbol="XAUTUSD",environment="demo",
            commit_sha=C,manifest_sha256=M,account_identity_sha256=hashlib.sha256(a.account.encode()).hexdigest(),
            epoch_origin_commit=OLD,epoch_origin_manifest=OM,epoch_preserved=True,
            reporting_digest="b"*64,reporting_start_utc=int(a.clock())-1,
            trading_authorized=False,execution_effect="none")
        a.reporting=SimpleNamespace(inspect=lambda:dict(self.session))
        self.sig=patch("gold_release_registry.admin_envelope_verified",return_value=True);self.sig.start();self.addCleanup(self.sig.stop)
    def set_gate(self,c,m,paused=True):
        (self.gate.root/"entry.json").write_bytes(canonical(dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=c,manifest_sha256=m,generation=7,paused=paused)))
    def preflight(self,action="gold_release_deploy"):
        return RuntimeAdapter.amendment_stopped_preflight(self.a,binding(action,C,M))
    def test_actual_checkpoint_and_inventory_evidence(self):
        before={n:(self.a.source/n).read_bytes() for n in ("episodes.sqlite","orders.sqlite","entry_qa.sqlite")}
        r=self.preflight()
        self.assertEqual(r["source_release"],release_name(OLD))
        self.assertEqual(r["target_release"],release_name(C))
        self.assertFalse(r["operation_authorized"]);self.assertFalse(r["deployment_authorized"])
        self.assertEqual(r["execution_effect"],"none")
        self.assertEqual(before,{n:(self.a.source/n).read_bytes() for n in before})
    def test_rollback_capture(self):
        self.b.select(C,M);self.set_gate(C,M)
        r=self.preflight("gold_release_rollback")
        self.assertEqual(r["target_release"],release_name(OLD))
        self.assertFalse(r["deployment_authorized"])
    def test_unpaused_rejected(self):
        self.set_gate(OLD,OM,paused=False)
        with self.assertRaises(PermissionError):self.preflight()
    def test_wrong_epoch_rejected(self):
        self.session["epoch_origin_commit"]="0"*40
        with self.assertRaises(PermissionError):self.preflight()
    def test_missing_checkpoint_rejected(self):
        (self.a.destination/cp.R/"manifest.json").unlink()
        with self.assertRaises(FileNotFoundError):self.preflight()
    def test_tampered_checkpoint_rejected(self):
        p=self.a.destination/cp.R/"manifest.json";p.write_text("{}")
        with self.assertRaises(PermissionError):self.preflight()
    def test_wrong_selector_rejected(self):
        self.b.select(C,M)
        with self.assertRaises((PermissionError,ValueError)):self.preflight()
    def test_review_required(self):
        self.a.review=None
        with self.assertRaises(PermissionError):self.preflight()
