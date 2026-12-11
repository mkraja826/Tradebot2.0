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
    def test_phase_profile_preserves_verified_copy(self):
        profile={}
        result=self.run_checkpoint(profile=profile)
        self.assertTrue(result["integrity_verified"])
        self.assertEqual(set(profile),{"copy_read_seconds","copy_write_seconds","copy_hash_seconds",
            "fsync_seconds","destination_hash_seconds","sqlite_integrity_seconds","source_identity_seconds"})
        self.assertTrue(all(type(v) is float and v>=0 for v in profile.values()))
    def test_profile_records_failed_phase(self):
        profile={}
        with patch.object(checkpoint_module,"digest_file",side_effect=TimeoutError("fixture timeout")):
            with self.assertRaises(TimeoutError):self.run_checkpoint(profile=profile)
        self.assertIn("destination_hash_seconds",profile)
        self.assertEqual(list(self.dest.iterdir()),[])
    def test_source_rewrite_with_restored_mtime_is_rejected(self):
        real=checkpoint_module.digest_file
        source=self.src/"episodes.sqlite"
        old=source.stat()
        def rewrite(path,deadline):
            value=real(path,deadline)
            if path.name=="episodes.sqlite":
                # Simulate an out-of-protocol writer closing its descriptor.
                # Even restoring mtime cannot restore the inode's ctime.
                with source.open("r+b") as f:
                    f.seek(-1,2);byte=f.read(1);f.seek(-1,2);f.write(bytes([byte[0]^1]));f.flush();os.fsync(f.fileno())
                os.utime(source,ns=(old.st_atime_ns,old.st_mtime_ns))
            return value
        with patch.object(checkpoint_module,"digest_file",side_effect=rewrite):
            with self.assertRaises(PermissionError):self.run_checkpoint()
        self.assertEqual(list(self.dest.iterdir()),[])
    def test_destination_corruption_is_rejected(self):
        with patch.object(checkpoint_module,"digest_file",return_value="0"*64):
            with self.assertRaises(ValueError):self.run_checkpoint()
        self.assertEqual(list(self.dest.iterdir()),[])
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
    def test_slow_preflight_does_not_spend_copy_budget(self):
        clock=[0.0]
        @contextmanager
        def guard():
            calls=0
            def check():
                nonlocal calls
                calls+=1
                if calls<=2:clock[0]+=100
                return True
            yield check
        with patch.object(checkpoint_module.time,'monotonic',side_effect=lambda:clock[0]):
            self.assertTrue(self.run_checkpoint(maintenance=guard)['integrity_verified'])
    def test_final_probe_cannot_exceed_copy_budget_and_publish(self):
        clock=[0.0]
        @contextmanager
        def guard():
            calls=0
            def check():
                nonlocal calls
                calls+=1
                if calls==3:clock[0]=20.0
                return True
            yield check
        with patch.object(checkpoint_module.time,'monotonic',side_effect=lambda:clock[0]):
            with self.assertRaises(PermissionError):self.run_checkpoint(maintenance=guard)
        self.assertEqual(list(self.dest.iterdir()),[])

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
