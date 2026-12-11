import json,tempfile,unittest
from pathlib import Path
from contextlib import contextmanager
from gold_release_registry import sha
from gold_release_switch import select,render,release_name,SELECTOR,PYTHON,BASE_ARGS
P=json.loads((Path(__file__).parent/"gold-amendment-policy.candidate.json").read_text())
OLD=P["base_composite_commit"];OM=P["base_manifest_sha256"]
NEW=P["commit"];NM=P["manifest_sha256"]
class SelectorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"releases";self.unit=Path(self.temp.name)/"unit"
        self.root.mkdir();self.unit.mkdir()
        for c in (OLD,NEW):(self.root/release_name(c)).mkdir()
        self.path=self.unit/SELECTOR
        self.path.write_bytes(render(self.root,release_name(OLD),OLD,OM))
        self.current=OLD;self.reloads=0;self.active=False;self.valid=True;self.verified=[]
    @contextmanager
    def maintenance(self):yield lambda:self.valid
    def call(self,*args):
        if args[0]=="daemon-reload":
            self.reloads+=1
            self.current=NEW if self.path.read_bytes()==render(self.root,release_name(NEW),NEW,NM) else OLD
            return ""
        manifest=NM if self.current==NEW else OM
        argv=(PYTHON,*BASE_ARGS,"--entry-gate-commit",self.current,"--entry-gate-manifest",manifest)
        return chr(10).join(["ActiveState="+("active" if self.active else "inactive"),"SubState="+("running" if self.active else "dead"),"MainPID="+("123" if self.active else "0"),"ControlPID=0","NeedDaemonReload=no","WorkingDirectory="+str(self.root/release_name(self.current)),"ExecStart={ argv[]="+" ".join(argv)+" ; }"])
    def verify(self,path,name,c,m):
        self.verified.append((c,m))
        return path==self.root/name and name==release_name(c) and (c,m) in ((OLD,OM),(NEW,NM))
    def switch(self,direction="deploy",**kw):
        args=dict(commit=NEW,manifest=NM,prior_commit=OLD,prior_manifest=OM,expected_selector_sha256=sha(self.path.read_bytes()),direction=direction,maintenance=self.maintenance,verify_release=self.verify,root=self.root,unit_dir=self.unit,call=self.call,trust=lambda p:p,directory=lambda p:p)
        args.update(kw);return select(**args)
    def test_deploy_and_rollback(self):
        r=self.switch();self.assertEqual(r["selected_release"],release_name(NEW))
        self.assertEqual(self.verified,[(OLD,OM),(NEW,NM)])
        self.assertFalse(r["operation_authorized"])
        r=self.switch("rollback");self.assertEqual(r["selected_release"],release_name(OLD))
        self.assertEqual(self.verified,[(OLD,OM),(NEW,NM),(NEW,NM),(OLD,OM)])
        self.assertEqual(self.path.read_bytes(),render(self.root,release_name(OLD),OLD,OM))
        self.assertEqual(self.reloads,2)
    def test_running_denied(self):
        self.active=True
        with self.assertRaises(PermissionError):self.switch()
        self.assertEqual(self.reloads,0)
    def test_unverified_source_denied(self):
        with self.assertRaises(PermissionError):self.switch(verify_release=lambda p,n,c,m:c==NEW)
        self.assertEqual(self.reloads,0)
    def test_unverified_target_denied(self):
        with self.assertRaises(PermissionError):self.switch(verify_release=lambda p,n,c,m:c==OLD)
        self.assertEqual(self.reloads,0)
    def test_incomplete_prior_denied(self):
        with self.assertRaises(ValueError):self.switch(prior_manifest=None)
    def test_same_identity_denied(self):
        with self.assertRaises(ValueError):self.switch(prior_commit=NEW)
    def test_stale_selector_denied(self):
        with self.assertRaises(PermissionError):self.switch(expected_selector_sha256="0"*64)
    def test_invalid_boundary_denied(self):
        self.valid=False
        with self.assertRaises(PermissionError):self.switch()
    def test_wrong_prior_manifest_denied(self):
        with self.assertRaises(PermissionError):self.switch(prior_manifest="0"*64)
