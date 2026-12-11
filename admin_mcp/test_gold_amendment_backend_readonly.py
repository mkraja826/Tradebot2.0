import unittest
from unittest.mock import patch
from gold_control_backend import RuntimeAdapter
from gold_control_client import binding
from gold_release_switch import release_name,render,SELECTOR,PYTHON,BASE_ARGS
from test_gold_amendment_pair import PairTests as Fixture,P

class AmendmentBackendTests(unittest.TestCase):
    def setUp(self):
        self.f=Fixture();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.a=self.f.adapter;self.a.amendment_policy=P
        self.a.amendment_pair_preflight=lambda p:RuntimeAdapter.amendment_pair_preflight(self.a,p)
        self.a.unit_dir=self.f.root/"unit";self.a.unit_dir.mkdir()
        self.a.runtime.call=self.call
        self.select(P["base_composite_commit"],P["base_manifest_sha256"])
    def select(self,c,m):
        self.c=c;self.m=m
        (self.a.unit_dir/SELECTOR).write_bytes(render(self.f.releases,release_name(c),c,m))
    def call(self,*args):
        assert args[0]=="show",args
        argv=(PYTHON,*BASE_ARGS,"--entry-gate-commit",self.c,"--entry-gate-manifest",self.m)
        return chr(10).join(["ActiveState=inactive","SubState=dead","MainPID=0","ControlPID=0","NeedDaemonReload=no","WorkingDirectory="+str(self.f.releases/release_name(self.c)),"ExecStart={ argv[]="+" ".join(argv)+" ; }"])
    def test_recognizes_prior_and_candidate(self):
        self.assertEqual(RuntimeAdapter.selector_state(self.a)[1],P["base_release"])
        self.select(P["commit"],P["manifest_sha256"])
        self.assertEqual(RuntimeAdapter.selector_state(self.a)[1],release_name(P["commit"]))
    def test_selector_wrong_manifest_rejected(self):
        self.select(P["base_composite_commit"],"0"*64)
        with self.assertRaises(PermissionError):RuntimeAdapter.selector_state(self.a)
    def test_both_inventories_and_journal(self):
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            for c,m in ((P["commit"],P["manifest_sha256"]),(P["base_composite_commit"],P["base_manifest_sha256"])):
                name=release_name(c)
                self.assertTrue(RuntimeAdapter.verify_target(self.a,self.f.releases/name,name,c,m))
            self.assertTrue(RuntimeAdapter.journal_compatible(self.a))
    def test_tampered_target_denied(self):
        (self.f.candidate/"recover_trading/broker.py").write_text("bad")
        with patch("gold_release_registry.admin_envelope_verified",return_value=True):
            with self.assertRaises(ValueError):
                RuntimeAdapter.verify_target(self.a,self.f.candidate,release_name(P["commit"]),P["commit"],P["manifest_sha256"])
    def test_invalid_binding_denied(self):
        with self.assertRaises(PermissionError):
            RuntimeAdapter.verify_target(self.a,self.f.candidate,release_name(P["commit"]),P["commit"],"0"*64)
    def test_unheld_operation_denied(self):
        a=RuntimeAdapter.__new__(RuntimeAdapter)
        a.commit=P['commit'];a.manifest=P['manifest_sha256']
        a.operation=None;a.operation_inode=None;a.runtime=self.a.runtime
        a.runtime.gate=type('Gate',(),{'root':self.f.root})()
        (self.f.root/'operation.lock').touch()
        for action in ('gold_release_deploy','gold_release_rollback','gold_resume','gold_entry_pause'):
            with self.subTest(action=action),self.assertRaises(PermissionError):
                a.apply(binding(action,a.commit,a.manifest),state_digest='a'*64,request_id='b'*64,fingerprint='c'*64)