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


class V23CheckpointTests(unittest.TestCase):
    setUp=Tests.setUp
    guard=Tests.guard
    run_checkpoint=Tests.run_checkpoint

    def make_v23(self):
        self.v23=self.root/'v23';self.v23.mkdir(mode=0o700)
        self.scope=dict(account_id='123',product_id=777,environment='delta_india_demo',symbol='XAUTUSD')
        raw=json.dumps(self.scope,sort_keys=True,separators=(',',':'))
        for name,app in zip(checkpoint_module.V23_JOURNALS,(0x47532833,0x47562319,0x47532354,0x47563233)):
            path=self.v23/name
            with closing(sqlite3.connect(path)) as db,db:
                db.execute('PRAGMA application_id='+str(app))
                if name==checkpoint_module.V23_JOURNALS[0]:
                    db.execute('CREATE TABLE state(id,scope)');db.execute('INSERT INTO state VALUES(1,?)',(raw,))
                elif name==checkpoint_module.V23_JOURNALS[1]:
                    db.execute('PRAGMA user_version=1')
                    db.execute('CREATE TABLE head(id,account,environment,symbol)')
                    db.execute("INSERT INTO head VALUES(1,'123','delta_india_demo','XAUTUSD')")
                elif name==checkpoint_module.V23_JOURNALS[2]:
                    db.execute('CREATE TABLE scope(value)');db.execute('INSERT INTO scope VALUES(?)',(raw,))
                else:
                    db.execute('PRAGMA user_version=1')
                    db.execute('CREATE TABLE scope(id,account,environment,symbol)')
                    db.execute("INSERT INTO scope VALUES(1,'123','delta_india_demo','XAUTUSD')")
                    db.execute('CREATE TABLE learning(trade_id TEXT PRIMARY KEY)')
                    db.execute("INSERT INTO learning VALUES('retained-trade')")
            path.chmod(0o600)

    def run_v23(self,**kw):
        args=dict(v23_source=self.v23,product_id=777);args.update(kw)
        return self.run_checkpoint(**args)

    def test_seven_files_preserved_and_verified_by_receipt(self):
        from gold_control_backend import verified_checkpoint
        from gold_control_client import binding,EFFECTS
        self.make_v23()
        paths=checkpoint_module.checkpoint_paths(self.src,self.v23)
        before={n:p.read_bytes() for n,p in paths.items()}
        result=self.run_v23();self.assertEqual(result['files'],7)
        root=self.dest/R
        manifest=json.loads((root/'manifest.json').read_bytes())
        self.assertEqual(manifest['version'],2)
        self.assertEqual(set(manifest['source_identity']),set(paths))
        self.assertFalse(result['restoration_authorized'])
        for n,p in paths.items():
            self.assertEqual(before[n],p.read_bytes())
            self.assertEqual(before[n],(root/n).read_bytes())
        ledger=self.root/'receipt.sqlite'
        receipt=dict(binding('gold_checkpoint',C,M),request_id=R,fingerprint='d'*64,
            status='succeeded',execution_effect=EFFECTS['gold_checkpoint'],postcondition_verified=True,
            state_digest='e'*64,checkpoint_manifest_sha256=result['checkpoint_manifest_sha256'])
        with closing(sqlite3.connect(ledger)) as db,db:
            db.execute('CREATE TABLE gold_control_claims(request_id,fingerprint,result,action,claimed_at)')
            db.execute('INSERT INTO gold_control_claims VALUES(?,?,?,?,?)',(R,'d'*64,json.dumps(receipt),'gold_checkpoint',1))
        args=dict(trust=lambda p:p,v23_source=self.v23,v23_scope=self.scope)
        report=verified_checkpoint(ledger,self.dest,self.src,C,M,**args)
        self.assertTrue(report['source_unchanged'])
        with self.assertRaises(PermissionError):
            verified_checkpoint(ledger,self.dest,self.src,C,M,trust=lambda p:p)
        with self.assertRaises(PermissionError):
            verified_checkpoint(ledger,self.dest,self.src,C,M,**dict(args,v23_scope=dict(self.scope,product_id=778)))
        os.utime(self.v23/'settings.sqlite',None)
        with self.assertRaises(PermissionError):
            verified_checkpoint(ledger,self.dest,self.src,C,M,**args)
        self.assertFalse(verified_checkpoint(ledger,self.dest,self.src,C,M,require_source_match=False,**args)['source_unchanged'])

    def test_wrong_product_rejected(self):
        self.make_v23()
        with self.assertRaisesRegex(PermissionError,'scope mismatch'):self.run_v23(product_id=778)
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_v23_sidecar_rejected(self):
        self.make_v23();(self.v23/'settings.sqlite-wal').touch()
        with self.assertRaisesRegex(PermissionError,'sidecar'):self.run_v23()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_v23_file_permission_rejected(self):
        self.make_v23();(self.v23/'settings.sqlite').chmod(0o644)
        with self.assertRaisesRegex(PermissionError,'private V2.3 journal'):self.run_v23()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_v23_backup_corruption_not_published(self):
        self.make_v23();original=checkpoint_module.digest_file
        def bad(path,deadline):
            return '0'*64 if path.name=='settings.sqlite' else original(path,deadline)
        with patch.object(checkpoint_module,'digest_file',side_effect=bad):
            with self.assertRaises(ValueError):self.run_v23()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_learning_scope_mismatch_blocks_checkpoint(self):
        self.make_v23()
        with closing(sqlite3.connect(self.v23/'v23-learning-operational.sqlite')) as db,db:
            db.execute("UPDATE scope SET account='456'")
        with self.assertRaisesRegex(PermissionError,'scope mismatch'):self.run_v23()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_learning_sidecar_blocks_checkpoint(self):
        self.make_v23();(self.v23/'v23-learning-operational.sqlite-journal').touch()
        with self.assertRaisesRegex(PermissionError,'sidecar'):self.run_v23()
        self.assertEqual(list(self.dest.iterdir()),[])
