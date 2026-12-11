"""Real epoch publication/SQLite reads with synthetic deployment/broker data."""
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import unittest
from contextlib import closing,contextmanager
from unittest.mock import patch
import test_gold_runtime_pause as fixture_module
from gold_control_client import binding
from gold_reporting_session import ReportingSession
from gold_runtime_gate import canonical

C=fixture_module.C;M=fixture_module.M;R='c'*64;F='d'*64;S='e'*64;CHECKPOINT='f'*64
class ReportingSessionTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.RuntimePauseTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        f=self.fixture;self.gate=f.gate;self.now=f.fixture.now
        self.gate.pause(self.gate.observe()['state_digest'])
        self.db=f.fixture.source/'episodes.sqlite'
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript('''CREATE TABLE gold_v2_runtime_owner(singleton INTEGER PRIMARY KEY,account_id TEXT);
                INSERT INTO gold_v2_runtime_owner VALUES(1,'123');
                CREATE TABLE gold_v2_episodes(client_id TEXT PRIMARY KEY,seed TEXT);
                CREATE TABLE gold_v2_episode_observations(client_id TEXT,observed_at INTEGER,result TEXT,PRIMARY KEY(client_id,observed_at));''')
            db.commit()
        self.db.chmod(0o600)
        self.add_episode('old',(self.now//300-2)*300)
        request=dict(binding('gold_release_deploy',C,M),method='execute',request_id=R,fingerprint=F,state_digest=S)
        with closing(sqlite3.connect(f.backend.ledger)) as db:
            db.execute('INSERT INTO gold_control_claims VALUES(?,?,?,?,?,NULL)',
                (R,F,'gold_release_deploy',hashlib.sha256(canonical(request)).hexdigest(),self.now));db.commit()
        self.session=ReportingSession(f.adapter.runtime,f.adapter.probe,ledger=f.backend.ledger,trust=lambda p:p,clock=lambda:self.now)
    def add_episode(self,cid,boundary,status='closed'):
        seed=dict(client_id=cid,symbol='XAUTUSD',account_id='123',flat_verified=True,signal_boundary=boundary,flat_observed_at=boundary+1)
        result=dict(symbol='XAUTUSD',execution_effect='none',status=status,size=0,fill_ids=[cid+'-entry',cid+'-exit'])
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('INSERT INTO gold_v2_episodes VALUES (?,?)',(cid,json.dumps(seed)))
            db.execute('INSERT INTO gold_v2_episode_observations VALUES (?,?,?)',(cid,boundary+2,json.dumps(result)));db.commit()
    @contextmanager
    def locks(self):
        fd=self.gate._open('operation.lock')
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.gate._locked(fcntl.LOCK_EX):yield
        finally:
            import os
            os.close(fd)
    def initialize(self,**kw):
        args=dict(request_id=R,fingerprint=F,state_digest=S,checkpoint_manifest_sha256=CHECKPOINT);args.update(kw)
        return self.session.initialize(**args)
    def test_fresh_zero_session_preserves_database_and_next_fill_is_one(self):
        before=self.db.read_bytes()
        with self.locks():result=self.initialize()
        self.assertTrue(result['initialized']);self.assertFalse(result['trading_authorized'])
        projection=self.session.projection()
        self.assertEqual(projection['numbered_trade_count'],0);self.assertEqual(projection['next_trade_number'],1)
        self.assertEqual(projection['session_pnl'],'0');self.assertEqual(projection['historical_episode_count'],1)
        self.assertEqual(before,self.db.read_bytes())
        self.now=(self.now//300+1)*300+10
        self.add_episode('new',self.now//300*300)
        projection=self.session.projection()
        self.assertEqual(projection['episodes'][0]['trade_number'],1)
        self.assertEqual(projection['next_trade_number'],2);self.assertIsNone(projection['session_pnl'])
    def test_original_numbering_module_is_unchanged(self):
        raw=Path(__file__).with_name('gold_trade_epoch.py').read_bytes().replace(b'\r\n',b'\n')
        blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        self.assertEqual(blob,'51c77ae5c6c2638d218799004b411f42d3811e0b')
    def test_no_real_locks_no_epoch(self):
        with self.assertRaises(PermissionError):self.initialize()
        self.assertFalse(self.session.path.exists())
    def test_wrong_deployment_binding_cannot_initialize(self):
        with self.locks():
            with self.assertRaises(PermissionError):self.initialize(state_digest='0'*64)
        self.assertFalse(self.session.path.exists())
    def test_unresolved_history_is_not_hidden_by_cutoff(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('UPDATE gold_v2_episode_observations SET result=?',(json.dumps(dict(symbol='XAUTUSD',status='unattributed_fill',execution_effect='none')),));db.commit()
        with self.locks():
            with self.assertRaises(PermissionError):self.initialize()
        self.assertFalse(self.session.path.exists())
    def test_unreconciled_account_cannot_initialize(self):
        self.fixture.raw['journal_reconciliation_verified']=False
        with self.locks():
            with self.assertRaises(PermissionError):self.initialize()
        self.assertFalse(self.session.path.exists())
    def test_existing_epoch_is_not_reset(self):
        with self.locks():self.initialize()
        before=self.session.path.read_bytes()
        with self.locks():self.initialize()
        self.assertEqual(before,self.session.path.read_bytes())
        self.assertEqual(self.session.path.stat().st_nlink,1)
    def test_bad_existing_epoch_is_never_overwritten(self):
        with self.locks():self.initialize()
        raw=self.session.path.read_bytes();doc=json.loads(raw);doc['manifest_sha256']='0'*64
        self.session.path.write_bytes(canonical(doc));bad=self.session.path.read_bytes()
        with self.locks():
            with self.assertRaises(PermissionError):self.initialize()
        self.assertEqual(bad,self.session.path.read_bytes());self.assertNotEqual(raw,bad)
    def test_failed_unpublished_write_cleans_only_temporary_metadata(self):
        with self.locks(),patch('gold_reporting_session.os.link',side_effect=OSError('synthetic publication failure')):
            with self.assertRaises(OSError):self.initialize()
        self.assertFalse(self.session.path.exists())
        self.assertEqual(list(self.gate.root.glob('.reporting-*')),[])
    def test_directory_fsync_failure_retains_published_epoch_without_reset(self):
        import os
        real=os.fsync;calls=[]
        def fail_directory(fd):
            calls.append(fd)
            if len(calls)==2:raise OSError('synthetic durability uncertainty')
            return real(fd)
        with self.locks(),patch('gold_reporting_session.os.fsync',side_effect=fail_directory):
            with self.assertRaises(OSError):self.initialize()
        retained=self.session.path.read_bytes()
        self.assertEqual(self.session.path.stat().st_nlink,1)
        with self.locks():self.initialize()
        self.assertEqual(retained,self.session.path.read_bytes())
    def test_epoch_remains_valid_after_claim_creation_window(self):
        with self.locks():self.initialize()
        self.now+=86400
        self.assertTrue(self.session.inspect()['initialized'])
    def test_future_cutoff_or_wrong_account_metadata_is_rejected(self):
        with self.locks():self.initialize()
        original=self.session.path.read_bytes()
        for change in ({'start_utc':self.now+1,'created_utc':self.now+1},{'account_identity_sha256':'0'*64}):
            with self.subTest(change=change):
                doc=json.loads(original);doc.update(change);self.session.path.write_bytes(canonical(doc))
                with self.assertRaises(PermissionError):self.session.inspect()

if __name__=='__main__':unittest.main()
