import json,tempfile,unittest,os
from pathlib import Path
from contextlib import contextmanager
from gold_release_registry import sha
from gold_runtime_gate import EntryGate,canonical,digest
from gold_release_switch import switch_paused_pair,render,release_name,SELECTOR,PYTHON,BASE_ARGS

P=json.loads((Path(__file__).parent/"gold-amendment-policy.candidate.json").read_text())
OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]
NEW=P["commit"];NM=P["manifest_sha256"]
class PairSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name);self.root=base/"releases";self.unit=base/"unit";self.groot=base/"gate"
        for p in (self.root,self.unit,self.groot):p.mkdir()
        for c in (OLD,NEW):(self.root/release_name(c)).mkdir()
        self.old=EntryGate(OLD,OM,root=self.groot,owner=os.geteuid(),trust_root=lambda p:p)
        self.new=EntryGate(NEW,NM,root=self.groot,owner=os.geteuid(),trust_root=lambda p:p)
        self.lock=self.groot/"entry.lock";self.lock.touch()
        self.policy=self.groot/"entry.json"
        self.policy.write_bytes(canonical(dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=OLD,manifest_sha256=OM,generation=9,paused=True)))
        self.path=self.unit/SELECTOR;self.path.write_bytes(render(self.root,release_name(OLD),OLD,OM))
        self.current=OLD;self.active=False;self.valid=True;self.reloads=0;self.holds=0
        self.fail_reload=False
    @contextmanager
    def maintenance(self):
        self.holds+=1
        yield lambda:self.valid
    def call(self,*args):
        if args[0]=="daemon-reload":
            self.reloads+=1
            if self.fail_reload:raise RuntimeError("simulated interrupted reload")
            self.current=NEW if self.path.read_bytes()==render(self.root,release_name(NEW),NEW,NM) else OLD
            return ""
        assert args[0]=="show"
        manifest=NM if self.current==NEW else OM
        argv=(PYTHON,*BASE_ARGS,"--entry-gate-commit",self.current,"--entry-gate-manifest",manifest)
        return chr(10).join(["ActiveState="+("active" if self.active else "inactive"),"SubState="+("running" if self.active else "dead"),"MainPID="+("123" if self.active else "0"),"ControlPID=0","NeedDaemonReload=no","WorkingDirectory="+str(self.root/release_name(self.current)),"ExecStart={ argv[]="+" ".join(argv)+" ; }"])
    def verify(self,path,name,c,m):
        return path==self.root/name and name==release_name(c) and (c,m) in ((OLD,OM),(NEW,NM))
    def switch(self,direction="deploy",**kw):
        a,b=(self.old,self.new) if direction=="deploy" else (self.new,self.old)
        args=dict(source_gate=a,target_gate=b,expected_state_digest=digest(a._read()),expected_selector_sha256=sha(self.path.read_bytes()),maintenance=self.maintenance,verify_release=self.verify,prior_commit=OLD,prior_manifest=OM,candidate_commit=NEW,candidate_manifest=NM,direction=direction,root=self.root,unit_dir=self.unit,call=self.call,trust=lambda p:p,directory=lambda p:p)
        args.update(kw);return switch_paused_pair(**args)
    def assert_denied_both(self):
        for g in (self.old,self.new):
            with g.entry_window() as allowed:self.assertFalse(allowed)
    def test_deploy_and_rollback_in_one_boundary_each(self):
        inode=self.lock.stat().st_ino
        r=self.switch()
        self.assertEqual(r["selected_release"],release_name(NEW))
        self.assertEqual(r["generation"],10)
        self.assertTrue(r["paused"]);self.assertFalse(r["operation_authorized"])
        self.assertEqual(self.holds,1);self.assertEqual(self.reloads,1)
        self.assert_denied_both()
        r=self.switch("rollback")
        self.assertEqual(r["selected_release"],release_name(OLD))
        self.assertEqual(r["generation"],11)
        self.assertEqual(self.holds,2);self.assertEqual(self.reloads,2)
        self.assertEqual(self.lock.stat().st_ino,inode)
        self.assert_denied_both()
    def test_interrupted_reload_remains_fail_closed(self):
        self.fail_reload=True
        with self.assertRaises(RuntimeError):self.switch()
        self.assertTrue(self.new.observe()["paused"])
        self.assertEqual(self.reloads,1)
        self.assert_denied_both()
    def test_running_service_rejected_without_write(self):
        self.active=True
        before=self.policy.read_bytes();selector=self.path.read_bytes()
        with self.assertRaises(PermissionError):self.switch()
        self.assertEqual(self.policy.read_bytes(),before)
        self.assertEqual(self.path.read_bytes(),selector)
        self.assertEqual(self.reloads,0)
    def test_unverified_target_rejected_without_write(self):
        before=self.policy.read_bytes()
        with self.assertRaises(PermissionError):self.switch(verify_release=lambda p,n,c,m:c==OLD)
        self.assertEqual(self.policy.read_bytes(),before)
        self.assertEqual(self.reloads,0)
    def test_wrong_direction_binding_rejected(self):
        with self.assertRaises(PermissionError):self.switch(target_gate=self.old)
        self.assertEqual(self.reloads,0)
    def test_stale_state_rejected(self):
        with self.assertRaises(PermissionError):self.switch(expected_state_digest="0"*64)
        self.assertEqual(self.reloads,0)
    def test_failed_boundary_rejected(self):
        self.valid=False
        with self.assertRaises(PermissionError):self.switch()
        self.assertEqual(self.reloads,0)
