import json,os,pathlib,tempfile,unittest
from gold_runtime_gate import EntryGate,gated_entry

C="a"*40;M="b"*64

class GateTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.t.name)
        self.lock=self.root/"entry.lock";self.lock.touch();self.lock.chmod(0o644)
        self.policy=self.root/"entry.json"
        self.data=dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=C,manifest_sha256=M,generation=0,paused=False)
        self.write()
        self.g=EntryGate(C,M,root=self.root,trust_root=lambda _:None,owner=os.geteuid())
    def tearDown(self):self.t.cleanup()
    def write(self):
        self.policy.write_text(json.dumps(self.data));self.policy.chmod(0o644)
    def allowed(self):
        with self.g.entry_window() as result:return result
    def test_entry_allowed(self):self.assertTrue(self.allowed())
    def test_missing_policy(self):
        self.policy.unlink();self.assertFalse(self.allowed())
    def test_missing_lock(self):
        self.lock.unlink();self.assertFalse(self.allowed())
    def test_wrong_release(self):
        self.data["commit_sha"]="f"*40;self.write();self.assertFalse(self.allowed())
    def test_wrong_scope(self):
        self.data["environment"]="live";self.write();self.assertFalse(self.allowed())
    def test_malformed_policy(self):
        self.policy.write_text("{");self.assertFalse(self.allowed())
    def test_untrusted_policy(self):
        self.policy.chmod(0o666);self.assertFalse(self.allowed())
    def test_symlink(self):
        target=self.root/"other";self.policy.rename(target);self.policy.symlink_to(target)
        self.assertFalse(self.allowed())
    def test_pause_cas(self):
        old=self.g.observe()
        r=self.g.pause(old["state_digest"])
        self.assertTrue(r["paused"]);self.assertEqual(r["generation"],1);self.assertFalse(self.allowed())
        with self.assertRaises(PermissionError):self.g.pause(old["state_digest"])
        self.assertFalse(self.g.pause(r["state_digest"])["changed"])
    def test_pause_cannot_race_dispatch(self):
        old=self.g.observe()
        with self.g.entry_window() as allowed:
            self.assertTrue(allowed)
            with self.assertRaises(BlockingIOError):self.g.pause(old["state_digest"])
        self.assertTrue(self.g.pause(old["state_digest"])["paused"])
    def test_dispatch_exception_not_swallowed(self):
        def fail():raise RuntimeError("dispatch failed")
        with self.assertRaises(RuntimeError):gated_entry(self.g,fail,lambda:"paused")
        self.assertTrue(self.allowed())
    def test_management_path_unaffected(self):
        self.g.pause(self.g.observe()["state_digest"])
        calls=[]
        result=gated_entry(self.g,lambda:calls.append("entry"),lambda:"paused")
        calls.append("management")
        self.assertEqual(result,"paused");self.assertEqual(calls,["management"])
