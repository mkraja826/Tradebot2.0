"""Synthetic Backend -> held maintenance -> real checkpoint integration."""
import json
import hashlib
import os
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch
import test_gold_maintenance_boundary as boundary_fixture
from gold_control_backend import Backend,MaintenanceAdapter,verified_checkpoint
from gold_control_client import Control
from gold_maintenance_checkpoint import checkpoint as real_checkpoint
C=boundary_fixture.C;M=boundary_fixture.M;R=boundary_fixture.R

class OperationalCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.fixture=boundary_fixture.MaintenanceTests();self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        f=self.fixture
        f.raw['broker_evidence_digest']='e'*64
        with closing(sqlite3.connect(f.src/'episodes.sqlite')) as db:
            db.executescript('CREATE TABLE gold_v2_episodes(client_id TEXT PRIMARY KEY,seed TEXT); CREATE TABLE gold_v2_episode_observations(client_id TEXT,observed_at INTEGER,result TEXT);')
            db.execute('INSERT INTO gold_v2_episodes VALUES (?,?)',('entry',json.dumps(dict(account_id='123',client_id='entry',symbol='XAUTUSD'))));db.commit()
        with closing(sqlite3.connect(f.src/'orders.sqlite')) as db:
            db.execute('CREATE TABLE orders(client_id TEXT PRIMARY KEY,symbol TEXT,status TEXT,detail TEXT)')
            db.execute('INSERT INTO orders VALUES (?,?,?,?)',('entry','XAUTUSD','acknowledged','{"id":1}'));db.commit()
        self.adapter=MaintenanceAdapter(C,M,account='123',owner=os.geteuid(),maintenance=f.boundary,source=f.src,destination=f.dest)
        self.authorized=True
        self.backend=Backend(self.adapter,f.root/'control.sqlite',claim=lambda *a:self.authorized)
        self.backend.initialize()
        self.client=Control(call=lambda method,**kw:self.backend.dispatch(dict(method=method,**kw),peer_uid=0))
        # Disposable directories deliberately are not a root-provisioned host
        # destination. Keep the actual copy, locks and verification primitives.
        self.copy=patch('gold_maintenance_checkpoint.checkpoint',side_effect=lambda **kw:real_checkpoint(**kw,trust_destination=lambda p:p))
        self.copy.start();self.addCleanup(self.copy.stop)
    def state(self):return self.client.observe('gold_checkpoint',C,M)
    def execute(self,state):return self.client.execute('gold_checkpoint',C,M,state['state_digest'],request_id=R,fingerprint='f'*64)
    def retained_checkpoint(self,**kw):
        return verified_checkpoint(self.backend.ledger,self.fixture.dest,self.fixture.src,C,M,trust=lambda p:p,**kw)
    def test_real_checkpoint_receipt_and_duplicate_fence(self):
        state=self.state();self.assertEqual(state['status'],'observed')
        self.assertFalse(state['operation_authorized'])
        result=self.execute(state)
        self.assertEqual(result['execution_effect'],'checkpoint_verified')
        manifest=json.loads((self.fixture.dest/R/'manifest.json').read_text())
        self.assertTrue(manifest['integrity_verified']);self.assertFalse(manifest['restoration_authorized'])
        self.assertEqual(result['checkpoint_manifest_sha256'],hashlib.sha256((self.fixture.dest/R/'manifest.json').read_bytes()).hexdigest())
        self.assertEqual(set(manifest['source_identity']),{'episodes.sqlite','orders.sqlite','entry_qa.sqlite'})
        with self.assertRaises(sqlite3.IntegrityError):self.execute(state)
        self.assertIsNone(self.adapter.guard)
    def test_retained_checkpoint_is_bound_to_durable_receipt(self):
        self.execute(self.state())
        self.assertTrue(self.retained_checkpoint()['integrity_verified'])
        self.assertFalse(self.retained_checkpoint()['restoration_authorized'])
        path=self.fixture.dest/R/'manifest.json'
        doc=json.loads(path.read_text());doc['integrity_verified']=False
        path.write_text(json.dumps(doc))
        with self.assertRaises(PermissionError):self.retained_checkpoint()
    def test_retained_copy_mutation_cannot_hide_by_restoring_mtime(self):
        self.execute(self.state())
        path=self.fixture.dest/R/'episodes.sqlite';old=path.stat()
        with path.open('r+b') as f:
            f.seek(-1,2);byte=f.read(1);f.seek(-1,2);f.write(bytes([byte[0]^1]));f.flush();os.fsync(f.fileno())
        os.utime(path,ns=(old.st_atime_ns,old.st_mtime_ns))
        with self.assertRaises(PermissionError):self.retained_checkpoint()
    def test_changed_source_never_implicitly_authorizes_restoration(self):
        self.execute(self.state())
        with closing(sqlite3.connect(self.fixture.src/'orders.sqlite')) as db:
            db.execute('INSERT INTO events VALUES(2)');db.commit()
        with self.assertRaises(PermissionError):self.retained_checkpoint()
        report=self.retained_checkpoint(require_source_match=False)
        self.assertFalse(report['source_unchanged']);self.assertFalse(report['restoration_authorized'])
    def test_unknown_newer_checkpoint_blocks_older_success(self):
        self.execute(self.state())
        with closing(sqlite3.connect(self.backend.ledger)) as db:
            db.execute("INSERT INTO gold_control_claims VALUES(?,?,'gold_checkpoint','{}',?,NULL)",('d'*64,'f'*64,2**62));db.commit()
        with self.assertRaises(PermissionError):self.retained_checkpoint()
    def test_missing_host_authority_never_copies(self):
        state=self.state();self.authorized=False
        with self.assertRaises(PermissionError):self.execute(state)
        self.assertEqual(list(self.fixture.dest.iterdir()),[])
    def test_preflight_uses_one_authenticated_probe(self):
        with patch.object(self.fixture,'probe',wraps=self.fixture.probe) as probe:
            self.assertEqual(self.state()['status'],'observed')
        self.assertEqual(probe.call_count,1)
    def test_changed_broker_evidence_rejects_bound_request(self):
        state=self.state();self.fixture.raw['broker_evidence_digest']='d'*64
        with self.assertRaises(PermissionError):self.execute(state)
        self.assertEqual(list(self.fixture.dest.iterdir()),[])
    def test_unverified_or_active_state_cannot_plan(self):
        for key,value in [('active',True),('writer',True)]:
            with self.subTest(key=key):
                setattr(self.fixture,key,value)
                self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
                setattr(self.fixture,key,False)
    def test_wrong_episode_account_cannot_plan(self):
        with closing(sqlite3.connect(self.fixture.src/'episodes.sqlite')) as db:
            db.execute('UPDATE gold_v2_episodes SET seed=?',(json.dumps(dict(account_id='456',client_id='entry',symbol='XAUTUSD')),));db.commit()
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_orphan_observation_cannot_plan(self):
        with closing(sqlite3.connect(self.fixture.src/'episodes.sqlite')) as db:
            db.execute("INSERT INTO gold_v2_episode_observations VALUES ('missing',1,'{}')");db.commit()
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_missing_authenticated_digest_cannot_plan(self):
        del self.fixture.raw['broker_evidence_digest']
        self.assertEqual(self.state()['status'],'backend_unavailable_or_unverified')
    def test_unintegrated_actions_remain_denied(self):
        self.assertEqual(self.client.observe('gold_resume',C,M)['status'],'backend_unavailable_or_unverified')
        with self.assertRaises(PermissionError):self.adapter.apply(dict(action='gold_checkpoint',symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=M),state_digest='a'*64,request_id=R,fingerprint='f'*64)

if __name__=='__main__':unittest.main()
