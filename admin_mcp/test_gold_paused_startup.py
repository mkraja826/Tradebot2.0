"""Disposable startup and gate transition tests; no live systemctl or broker."""
import os,tempfile,unittest
from pathlib import Path
from contextlib import contextmanager
from gold_runtime_gate import EntryGate
from gold_release_switch import prepare_paused_gate,start_paused,resume_gate,release_name,PYTHON,BASE_ARGS
C="a"*40;M="b"*64
class StartupTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name);self.gate=EntryGate(C,M,root=self.root,trust_root=lambda p:None,owner=os.geteuid())
        self.running=False;self.valid=True;self.starts=0
    @contextmanager
    def maintenance(self):yield lambda:self.valid
    def call(self,*args):
        if args[0]=="start":self.starts+=1;self.running=True;return ""
        argv=" ".join((PYTHON,*BASE_ARGS,"--entry-gate-commit",C,"--entry-gate-manifest",M))
        return "\n".join(["ActiveState="+("active" if self.running else "inactive"),"SubState="+("running" if self.running else "dead"),"MainPID="+("123" if self.running else "0"),"ControlPID=0","NeedDaemonReload=no","WorkingDirectory="+str(self.root/release_name(C)),"ExecStart={ argv[]="+argv+" ; }"])
    def prepare(self):return prepare_paused_gate(self.gate,maintenance=self.maintenance)
    def start(self,**kw):
        args=dict(gate=self.gate,verify_release=lambda *a:True,maintenance=self.maintenance,verify_runtime=lambda *a:True,root=self.root,call=self.call)
        args.update(kw);return start_paused(**args)
    def test_paused_start_and_guarded_resume(self):
        p=self.prepare();self.assertTrue(p["paused"])
        self.assertTrue(self.start()["entry_paused"])
        with self.gate.entry_window() as allowed:self.assertFalse(allowed)
        with self.assertRaises(PermissionError):resume_gate(self.gate,p["state_digest"],verify_ready=lambda:False)
        self.assertTrue(self.gate.observe()["paused"])
        self.assertFalse(resume_gate(self.gate,p["state_digest"],verify_ready=lambda:True)["paused"])
        with self.gate.entry_window() as allowed:self.assertTrue(allowed)
    def test_existing_lock_preserved(self):
        self.prepare();i=(self.root/"entry.lock").stat().st_ino
        self.prepare();self.assertEqual(i,(self.root/"entry.lock").stat().st_ino)
    def test_missing_gate_denied(self):
        with self.assertRaises(FileNotFoundError):self.start()
        self.assertEqual(self.starts,0)
    def test_wrong_release_denied(self):
        self.prepare()
        with self.assertRaises(PermissionError):self.start(verify_release=lambda *a:False)
        self.assertEqual(self.starts,0)
    def test_uncertain_runtime_stays_paused(self):
        self.prepare()
        with self.assertRaises(RuntimeError):self.start(verify_runtime=lambda *a:False)
        self.assertTrue(self.gate.observe()["paused"])
    def test_stale_resume_denied(self):
        self.prepare()
        with self.assertRaises(PermissionError):resume_gate(self.gate,"f"*64,verify_ready=lambda:True)
    def test_maintenance_denied(self):
        self.valid=False
        with self.assertRaises(PermissionError):self.prepare()
        self.assertFalse((self.root/"entry.json").exists())
