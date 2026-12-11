import json,os,tempfile,unittest
from contextlib import contextmanager
from pathlib import Path
from gold_release_registry import sha
from gold_runtime_gate import EntryGate,canonical,digest
from gold_release_switch import rebind_paused_gate,render,release_name,SELECTOR

P=json.loads((Path(__file__).parent/"gold-amendment-policy.candidate.json").read_text())
OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]
NEW=P["commit"];NM=P["manifest_sha256"]

class GateTransferTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        base=Path(self.tmp.name);self.root=base/"releases";self.unit=base/"unit";self.groot=base/"gate"
        for p in (self.root,self.unit,self.groot):p.mkdir()
        for c in (OLD,NEW):(self.root/release_name(c)).mkdir()
        self.old=EntryGate(OLD,OM,root=self.groot,owner=os.geteuid(),trust_root=lambda p:p)
        self.new=EntryGate(NEW,NM,root=self.groot,owner=os.geteuid(),trust_root=lambda p:p)
        self.lock=self.groot/"entry.lock";self.lock.touch()
        self.policy=self.groot/"entry.json"
        self.data=dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=OLD,manifest_sha256=OM,generation=7,paused=True)
        self.policy.write_bytes(canonical(self.data))
        self.path=self.unit/SELECTOR;self.path.write_bytes(render(self.root,release_name(OLD),OLD,OM))
        self.selected=OLD;self.active=False;self.valid=True;self.checked=[]
    @contextmanager
    def maintenance(self):yield lambda:self.valid
    def call(self,*args):
        assert args[0]=="show",args
        return chr(10).join(["ActiveState="+("active" if self.active else "inactive"),"SubState="+("running" if self.active else "dead"),"MainPID="+("123" if self.active else "0"),"ControlPID=0","NeedDaemonReload=no","WorkingDirectory="+str(self.root/release_name(self.selected))])
    def verify(self,path,name,c,m):
        self.checked.append((c,m))
        return path==self.root/name and name==release_name(c) and (c,m) in ((OLD,OM),(NEW,NM))
    def transfer(self,**kw):
        args=dict(source_gate=self.old,target_gate=self.new,expected_state_digest=digest(self.data),expected_selector_sha256=sha(self.path.read_bytes()),maintenance=self.maintenance,verify_release=self.verify,root=self.root,unit_dir=self.unit,call=self.call,trust=lambda p:p,directory=lambda p:p)
        args.update(kw);return rebind_paused_gate(**args)
    def test_transfer_keeps_pause_and_inode(self):
        before=self.lock.stat().st_ino
        r=self.transfer()
        self.assertEqual(self.checked,[(OLD,OM),(NEW,NM)])
        self.assertFalse(r["operation_authorized"]);self.assertTrue(r["paused"])
        self.assertEqual(self.new.observe()["generation"],8)
        self.assertEqual(self.lock.stat().st_ino,before)
        self.assertEqual(self.path.read_bytes(),render(self.root,release_name(OLD),OLD,OM))
        for g in (self.old,self.new):
            with g.entry_window() as allowed:self.assertFalse(allowed)
    def test_reverse_transfer(self):
        self.transfer()
        self.data=self.new._read();self.selected=NEW
        self.path.write_bytes(render(self.root,release_name(NEW),NEW,NM))
        self.transfer(source_gate=self.new,target_gate=self.old)
        self.assertEqual(self.old.observe()["generation"],9)
        self.assertTrue(self.old.observe()["paused"])
    def test_running_denied(self):
        self.active=True
        with self.assertRaises(PermissionError):self.transfer()
        self.assertEqual(self.old._read(),self.data)
    def test_unpaused_denied(self):
        self.data["paused"]=False;self.policy.write_bytes(canonical(self.data))
        with self.assertRaises(PermissionError):self.transfer()
        self.assertEqual(self.old._read(),self.data)
    def test_stale_digest_denied(self):
        with self.assertRaises(PermissionError):self.transfer(expected_state_digest="0"*64)
        self.assertEqual(self.old._read(),self.data)
    def test_unverified_target_denied(self):
        with self.assertRaises(PermissionError):self.transfer(verify_release=lambda p,n,c,m:c==OLD)
        self.assertEqual(self.old._read(),self.data)
    def test_unverified_source_denied(self):
        with self.assertRaises(PermissionError):self.transfer(verify_release=lambda p,n,c,m:c==NEW)
        self.assertEqual(self.old._read(),self.data)
    def test_maintenance_denied(self):
        self.valid=False
        with self.assertRaises(PermissionError):self.transfer()
        self.assertEqual(self.old._read(),self.data)
    def test_wrong_selector_denied(self):
        with self.assertRaises(PermissionError):self.transfer(expected_selector_sha256="0"*64)
    def test_lock_contention_denied(self):
        import fcntl
        with self.lock.open("rb") as f:
            fcntl.flock(f,fcntl.LOCK_SH|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.transfer()
        self.assertEqual(self.old._read(),self.data)
    def test_generation_exhaustion_denied(self):
        self.data["generation"]=2**63-2;self.policy.write_bytes(canonical(self.data))
        with self.assertRaises(ValueError):self.transfer()
        self.assertEqual(self.old._read(),self.data)
