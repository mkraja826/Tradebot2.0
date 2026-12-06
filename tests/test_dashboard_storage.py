import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from tradebot.dashboard_storage import StorageMaintenance
from ops import nexustrade_storage_worker as worker

class StorageQueueTests(unittest.TestCase):
    def test_only_owner_same_origin_nonce_and_fixed_arguments_can_stage(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'requests').mkdir()
            s = StorageMaintenance(d, 'owner@example.test')
            good = {'Origin': 'https://tradingbot.micirql.com', 'Cf-Access-Authenticated-User-Email': 'owner@example.test', 'X-Nexus-Storage-CSRF': s.csrf}
            for field, wrong in [('Origin', 'https://evil.test'), ('Cf-Access-Authenticated-User-Email', 'other@example.test'), ('X-Nexus-Storage-CSRF', '')]:
                with self.subTest(field=field), self.assertRaises(PermissionError):
                    s.submit('scan', {}, {**good, field: wrong})
            for action, body in [('shell', {}), ('scan', {'path': '/'}), ('execute', {'plan_id': '../x', 'fingerprint': 'a'*64})]:
                with self.assertRaises(ValueError):
                    s.submit(action, body, good)
            self.assertEqual(list(Path(d, 'requests').iterdir()), [])
            with patch.object(os, 'O_NOFOLLOW', getattr(os, 'O_NOFOLLOW', 0), create=True):
                r = s.submit('scan', {}, good)
            self.assertEqual(r['status'], 'pending')
            req = json.loads(Path(d, 'requests', r['id']+'.json').read_text())
            self.assertEqual(req['action'], 'scan')
            self.assertNotIn('csrf', req)
            with self.assertRaises(ValueError):
                s.status('../config')

class StorageWorkerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'POSIX worker queue')
    def test_durable_consumption_prevents_duplicate_execution(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d)
            for name in ('requests','receipts','plans'):(base/name).mkdir()
            (base/'config.json').write_text(json.dumps({'request_uid':os.getuid(),'reader_gid':os.getgid(),'owner_email':'owner@example.test'}))
            pid='1'*32;fingerprint='a'*64;now=int(time.time())
            (base/'plans'/(pid+'.json')).write_text(json.dumps({'state':'ready','expires':now+600,'fingerprint':fingerprint,'items':[]}))
            def write_atomic(path,value,gid=None):path.write_text(json.dumps(value))
            calls=[]
            def execute(plan, fp, at):
                self.assertEqual(json.loads((base/'plans'/(pid+'.json')).read_text())['state'],'consumed')
                calls.append(fp)
                return {'status':'succeeded','removed_files':0,'execution_effect':'none'}
            with patch.object(worker,'atomic',side_effect=write_atomic),patch.object(worker,'execute_plan',side_effect=execute):
                for rid in ('2'*32,'3'*32):
                    p=base/'requests'/(rid+'.json')
                    p.write_text(json.dumps({'id':rid,'operator':'owner@example.test','created':now,'action':'execute','plan_id':pid,'fingerprint':fingerprint}))
                    p.chmod(0o600)
                    worker.process(base)
            self.assertEqual(len(calls),1)
            self.assertEqual(json.loads((base/'receipts'/('3'*32+'.json')).read_text())['status'],'rejected')

    def fake_stat(self, p):
        s = p.lstat()
        return SimpleNamespace(st_dev=s.st_dev, st_ino=s.st_ino, st_size=s.st_size, st_mtime_ns=s.st_mtime_ns,
                               st_ctime_ns=s.st_ctime_ns, st_uid=0, st_mode=s.st_mode, st_nlink=s.st_nlink,
                               st_mtime=s.st_mtime, st_ctime=s.st_ctime, st_blocks=getattr(s,'st_blocks',8))

    def test_reviewed_fixture_cleanup_and_changed_plan_rejection(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root/'download.body'; f.write_bytes(b'cached wheel')
            now = int(time.time()) + worker.MIN_AGE + 10
            # Fixture-only path resolver; production retains root ownership checks.
            with patch.object(worker, 'safe_file', side_effect=lambda r,p:r/p), patch.object(worker, 'regular', side_effect=self.fake_stat):
                private, public = worker.make_plan(now, (root,))
                self.assertEqual(public['file_count'], 1)
                self.assertTrue(f.exists())  # scan is read-only
                with self.assertRaises(ValueError):worker.execute_plan(private, '0'*64, now, (root,))
                with self.assertRaises(ValueError):worker.execute_plan(private, private['fingerprint'], now+601, (root,))
                f.write_bytes(b'changed cache')
                with self.assertRaises(ValueError):worker.execute_plan(private, private['fingerprint'], now, (root,))
                private, public = worker.make_plan(now, (root,))
                with patch.object(worker.os, 'statvfs', return_value=SimpleNamespace(f_bavail=100,f_frsize=4096), create=True):
                    r = worker.execute_plan(private, private['fingerprint'], now, (root,))
                self.assertEqual(r['removed_files'],1)
                self.assertFalse(f.exists())

    def test_fresh_files_and_hardlinks_are_not_selected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);f=root/'fresh';f.write_text('fresh')
            with patch.object(worker,'safe_file',side_effect=lambda r,p:r/p),patch.object(worker,'regular',side_effect=self.fake_stat):
                self.assertEqual(worker.make_plan(time.time(),(root,))[1]['file_count'],0)
            os.link(f, root/'linked')
            with self.assertRaises(ValueError):worker.regular(f)

    def test_root_symlink_and_non_cache_relative_paths_are_rejected(self):
        with self.assertRaises(ValueError):worker.safe_file(Path('/'), '../etc/passwd')
        with self.assertRaises(ValueError):worker.safe_file(Path('/'), '/etc/passwd')

    def test_no_arbitrary_roots_in_production_policy(self):
        self.assertEqual(worker.ROOTS,(Path('/root/.cache/pip'),Path('/var/cache/apt/archives')))
        self.assertEqual(worker.MIN_AGE,7*86400)

if __name__ == '__main__':unittest.main()
