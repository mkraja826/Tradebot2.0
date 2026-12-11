"""Disposable epoch/journal snapshots; no broker, services or credentials."""
import json
import os
import sqlite3
from pathlib import Path
import pwd
import subprocess
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
import test_gold_reporting_session as session_fixture
import gold_reporting_snapshot as snapshot

class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.f=session_fixture.ReportingSessionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.session=self.f.session
        with self.f.locks():self.f.initialize()
        self.directory=self.session.path.parent/'snapshots';self.directory.mkdir(mode=0o755)
        self.path=self.directory/'session.json'
        p=patch('gold_reporting_snapshot.trusted_directory',lambda path:path);p.start();self.addCleanup(p.stop)
    def publish(self):return snapshot.publish(self.session,now=self.f.now,directory=self.directory)
    def read(self,now=None):
        return snapshot.read_session(now=self.f.now if now is None else now,path=self.path,epoch=self.session.path,owner=os.geteuid())
    def test_initial_zero_next_one_and_database_bytes_unchanged(self):
        before=self.f.db.read_bytes();doc=self.publish();read=self.read()
        self.assertEqual(doc['numbered_trade_count'],0);self.assertEqual(read['next_trade_number'],1)
        self.assertEqual(read['session_pnl'],'0');self.assertFalse(read['trading_authorized'])
        self.assertEqual(before,self.f.db.read_bytes());self.assertEqual(self.path.stat().st_mode&0o777,0o644)
    def test_next_filled_episode_keeps_journal_number_and_redacts_client_identity(self):
        self.f.now=(self.f.now//300+1)*300+10;self.f.add_episode('private-fixture-client',self.f.now//300*300)
        doc=self.publish();self.assertEqual(doc['episodes'][0]['trade_number'],1)
        self.assertEqual(doc['next_trade_number'],2);self.assertIsNone(doc['session_pnl'])
        self.assertNotIn('private-fixture-client',self.path.read_text())
        self.assertNotIn('client_id',self.path.read_text());self.assertNotIn('account_id',self.path.read_text())
    def test_stale_or_missing_snapshot_does_not_return_legacy_reporting(self):
        self.assertEqual(self.read()['status'],'reporting_unavailable')
        self.publish();self.assertEqual(self.read(self.f.now+91)['status'],'reporting_unavailable')
    def test_lost_private_epoch_does_not_reset_existing_public_reporting(self):
        self.publish();self.session.path.unlink();self.assertEqual(self.read()['status'],'reporting_unavailable')
        self.path.unlink();self.assertEqual(self.read()['status'],'reporting_unavailable')
    def test_historical_uncertainty_withholds_next_number_and_zero_pnl(self):
        with closing(sqlite3.connect(self.f.db)) as db:
            db.execute('UPDATE gold_v2_episode_observations SET result=?',
                (json.dumps(dict(symbol='XAUTUSD',status='unattributed_fill',execution_effect='none')),));db.commit()
        doc=self.publish();self.assertIsNone(doc['next_trade_number']);self.assertIsNone(doc['session_pnl'])
        self.assertEqual(doc['historical_unresolved_count'],1)
    def test_unsafe_permissions_symlink_and_duplicate_fields_fail_closed(self):
        self.publish();raw=self.path.read_bytes();self.path.chmod(0o666)
        self.assertEqual(self.read()['status'],'reporting_unavailable');self.path.chmod(0o644)
        self.path.write_bytes(b'{"version":1,'+raw[1:])
        self.assertEqual(self.read()['status'],'reporting_unavailable')
        self.path.unlink();self.path.symlink_to(self.session.path)
        self.assertEqual(self.read()['status'],'reporting_unavailable')
    def test_public_counter_and_pnl_tampering_is_rejected(self):
        doc=self.publish()
        for change in (dict(session_pnl='10'),dict(next_trade_number=99),dict(numbered_trade_count=True),dict(extra='private_fixture')):
            with self.subTest(change=change):
                self.path.write_text(json.dumps(dict(doc,**change)))
                self.assertEqual(self.read()['status'],'reporting_unavailable')
    def test_failed_refresh_preserves_old_timestamp_and_never_invents_zero(self):
        self.publish();before=self.path.read_bytes()
        with patch.object(self.session,'projection',side_effect=ValueError('synthetic journal uncertainty')):
            with self.assertRaises(ValueError):self.publish()
        self.assertEqual(before,self.path.read_bytes());self.assertEqual(self.read(self.f.now+91)['status'],'reporting_unavailable')

class KernelReadTests(unittest.TestCase):
    @unittest.skipUnless(os.geteuid()==0 and os.environ.get('RECOVER_GOLD_REPORT_TESTS')=='1','opt-in disposable root reporting acceptance required')
    def test_unprivileged_reader_can_read_snapshot_but_not_private_epoch(self):
        service=pwd.getpwnam('recover-approval');self.assertNotEqual(service.pw_uid,0)
        bootstrap=Path('/opt/recover-admin-v2/bootstrap')
        self.assertEqual((bootstrap/'gold_reporting_snapshot.py').read_bytes(),Path(snapshot.__file__).read_bytes())
        f=SnapshotTests();f.setUp();self.addCleanup(f.doCleanups)
        # /var/lib is a protected ancestor, unlike world-writable /tmp. This
        # case runs only on the disposable CI host, never the trading VM.
        with tempfile.TemporaryDirectory(prefix='gold-reporting-acceptance-',dir='/var/lib') as name:
            root=Path(name);root.chmod(0o755);directory=root/'snapshots';directory.mkdir(mode=0o755)
            epoch=root/'epoch.json'
            with os.fdopen(os.open(epoch,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as stream:stream.write(f.session.path.read_bytes())
            # The child imports production validation in a fresh process.
            for path in (*reversed(directory.parents),directory):
                info=path.lstat();self.assertEqual(info.st_uid,0);self.assertFalse(info.st_mode&0o022)
            snapshot.publish(f.session,now=f.f.now,directory=directory)
            code='''import sys,json,os
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from gold_reporting_snapshot import read_session
epoch=Path(sys.argv[3])
report=read_session(now=int(sys.argv[4]),path=Path(sys.argv[2]),epoch=epoch)
try:epoch.read_bytes();private_read=True
except PermissionError:private_read=False
print(json.dumps(dict(status=report['status'],next_trade_number=report.get('next_trade_number'),private_read=private_read,uid=os.geteuid())))
'''
            result=subprocess.run(['/usr/bin/python3','-I','-B','-c',code,str(bootstrap),str(directory/'session.json'),str(epoch),str(f.f.now)],
                user=service.pw_uid,group=service.pw_gid,extra_groups=[],env={'PATH':'/usr/bin:/bin'},capture_output=True,check=True,timeout=10)
            self.assertEqual(json.loads(result.stdout),dict(status='observed',next_trade_number=1,private_read=False,uid=service.pw_uid))

if __name__=='__main__':unittest.main()
