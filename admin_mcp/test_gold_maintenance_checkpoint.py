import os,sqlite3,tempfile,pathlib,unittest,json
from unittest.mock import patch
import gold_maintenance_checkpoint as checkpoint_module
from contextlib import closing,contextmanager
from gold_maintenance_checkpoint import checkpoint,JOURNALS
C="a"*40;M="b"*64;R="c"*64
class Tests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=pathlib.Path(self.t.name);self.src=self.root/"source";self.dest=self.root/"backups"
        self.src.mkdir();self.dest.mkdir();self.ok=True;self.calls=0
        for name in JOURNALS:
            with closing(sqlite3.connect(self.src/name)) as db:
                db.execute("CREATE TABLE events(id INTEGER)");db.execute("INSERT INTO events VALUES(1)")
                if name!="entry_qa.sqlite":
                    db.execute("CREATE TABLE gold_v2_runtime_owner(singleton INTEGER,account_id TEXT)")
                    db.execute("INSERT INTO gold_v2_runtime_owner VALUES(1,'123')")
                db.commit()
            (self.src/name).chmod(0o600)
    @contextmanager
    def guard(self):
        def check():
            self.calls+=1;return self.ok
        yield check
    def run_checkpoint(self,**kw):
        args=dict(request_id=R,commit_sha=C,manifest_sha256=M,maintenance=self.guard,account="123",owner=os.geteuid(),
                  source=self.src,destination=self.dest,seconds=10,trust_destination=lambda _:None)
        args.update(kw);return checkpoint(**args)
    def test_verified_copy(self):
        old={p.name:p.read_bytes() for p in self.src.iterdir()}
        r=self.run_checkpoint();self.assertEqual(r["files"],3);self.assertTrue(r["integrity_verified"])
        self.assertFalse(r["logical_cross_database_consistency_verified"]);self.assertFalse(r["restoration_authorized"])
        self.assertEqual(old,{p.name:p.read_bytes() for p in self.src.iterdir()})
        for name in JOURNALS:self.assertEqual((self.dest/R/name).read_bytes(),old[name])
        self.assertEqual((self.dest/R).stat().st_mode&0o777,0o700)
        self.assertGreaterEqual(self.calls,3)
    def test_no_maintenance_no_copy(self):
        self.ok=False
        with self.assertRaises(PermissionError):self.run_checkpoint()
        self.assertEqual(list(self.dest.iterdir()),[])
    def test_wrong_account(self):
        with self.assertRaises(PermissionError):self.run_checkpoint(account="456")
    def test_sidecar_refused(self):
        (self.src/"episodes.sqlite-journal").touch()
        with self.assertRaises(PermissionError):self.run_checkpoint()
    def test_symlink_refused(self):
        p=self.src/"episodes.sqlite";p.unlink();p.symlink_to(self.src/"orders.sqlite")
        with self.assertRaises(ValueError):self.run_checkpoint()
    def test_final_guard_failure_not_published(self):
        @contextmanager
        def guard():
            count=0
            def check():
                nonlocal count
                count+=1;return count<3
            yield check
        with self.assertRaises(PermissionError):self.run_checkpoint(maintenance=guard)
        self.assertFalse((self.dest/R).exists())
        self.assertEqual(list(self.dest.iterdir()),[])
    def test_duplicate_checkpoint_refused(self):
        self.run_checkpoint()
        with self.assertRaises(FileExistsError):self.run_checkpoint()

    def test_copy_timeout_cleans_unpublished_staging(self):
        before={p.name:p.read_bytes() for p in self.src.iterdir()}
        with patch.object(checkpoint_module,"digest_file",side_effect=TimeoutError("fixture timeout")):
            with self.assertRaises(TimeoutError):self.run_checkpoint()
        self.assertEqual(list(self.dest.iterdir()),[])
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.src.iterdir()})
    def test_post_rename_failure_preserves_published_checkpoint(self):
        real=checkpoint_module.fsync_dir
        def fail_parent(p):
            if p==self.dest:raise OSError("fixture publication durability uncertain")
            return real(p)
        with patch.object(checkpoint_module,"fsync_dir",side_effect=fail_parent):
            with self.assertRaises(OSError):self.run_checkpoint()
        self.assertTrue((self.dest/R/"manifest.json").is_file())
        self.assertEqual([p.name for p in self.dest.iterdir()],[R])
        with self.assertRaises(FileExistsError):self.run_checkpoint()
