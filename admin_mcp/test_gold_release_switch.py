import os,tempfile,unittest
from pathlib import Path
from contextlib import contextmanager
from gold_release_registry import sha
from gold_release_switch import select,render,release_name,BASELINE,SELECTOR,PYTHON,BASE_ARGS
C="a"*40;M="b"*64
class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)/"releases";self.unit=Path(self.t.name)/"unit"
        self.root.mkdir();self.unit.mkdir()
        for n in (BASELINE,release_name(C)):(self.root/n).mkdir()
        self.path=self.unit/SELECTOR;self.path.write_bytes(render(self.root,BASELINE))
        self.current=BASELINE;self.active=False;self.reloads=0;self.valid=True
    @contextmanager
    def maintenance(self):yield lambda:self.valid
    def call(self,*args):
        if args[0]=="daemon-reload":
            self.reloads+=1
            self.current=release_name(C) if b"--entry-gate-commit" in self.path.read_bytes() else BASELINE
            return ""
        argv=(PYTHON,*BASE_ARGS) if self.current==BASELINE else (PYTHON,*BASE_ARGS,"--entry-gate-commit",C,"--entry-gate-manifest",M)
        return "\n".join(["ActiveState="+("active" if self.active else "inactive"),"SubState="+("running" if self.active else "dead"),
                          "MainPID="+("123" if self.active else "0"),"ControlPID=0","NeedDaemonReload=no",
                          "WorkingDirectory="+str(self.root/self.current),"ExecStart={ argv[]="+" ".join(argv)+" ; }"])
    def switch(self,direction="deploy",**kw):
        args=dict(commit=C,manifest=M,expected_selector_sha256=sha(self.path.read_bytes()),direction=direction,
                  maintenance=self.maintenance,verify_release=lambda *a:True,root=self.root,unit_dir=self.unit,
                  call=self.call,trust=lambda p:p,directory=lambda p:p)
        args.update(kw);return select(**args)
    def test_deploy_and_rollback_selection_only(self):
        r=self.switch();self.assertTrue(r["selector_verified"]);self.assertFalse(r["runtime_health_verified"])
        self.assertIn(b"--entry-gate-commit",self.path.read_bytes())
        r=self.switch("rollback");self.assertEqual(r["selected_release"],BASELINE)
        self.assertEqual(self.path.read_bytes(),render(self.root,BASELINE));self.assertEqual(self.reloads,2)
    def test_running_service_denied(self):
        self.active=True
        with self.assertRaises(PermissionError):self.switch()
        self.assertEqual(self.reloads,0)
    def test_wrong_digest(self):
        with self.assertRaises(PermissionError):self.switch(expected_selector_sha256="f"*64)
    def test_unverified_target(self):
        with self.assertRaises(PermissionError):self.switch(verify_release=lambda *a:False)
        self.assertEqual(self.reloads,0)
    def test_unverified_maintenance(self):
        self.valid=False
        with self.assertRaises(PermissionError):self.switch()
    def test_unconfirmed_reload(self):
        original=self.call
        def no_reload(*args):return "" if args[0]=="daemon-reload" else original(*args)
        with self.assertRaises(RuntimeError):self.switch(call=no_reload)
        self.assertIn(b"--entry-gate-commit",self.path.read_bytes())

    def test_v23_namespace_write_scope_is_removed_by_legacy_rollback_selector(self):
        from unittest.mock import patch
        import gold_release_registry as registry
        with patch.object(registry,'v23_scope',side_effect=lambda c,m:(c,m)==(C,M)):
            selected=render(self.root,release_name(C),C,M)
            self.assertIn(b'ReadWritePaths=/var/lib/recover-trading/gold-v23-execution\n',selected)
            prior=render(self.root,release_name(registry.V23_BASE_COMMIT),registry.V23_BASE_COMMIT,registry.V23_BASE_MANIFEST)
            self.assertNotIn(b'ReadWritePaths=',prior)
            self.assertIn(b'recover_trading.gold_v2_mark_runtime',prior)
