"""Isolated real-ledger host acceptance; all systemd effects are simulated."""
from contextlib import closing,nullcontext
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch,Mock
import approval_intent
from host_operations import Host
import host_operations as h
from host_operation_spec import validate,patch_document


class HostTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'artifacts').mkdir()
        self.path=self.root/'approval.sqlite';self.policy={'operators':['alice'],'allowed_actions':['admin_operation']}
        with closing(sqlite3.connect(self.path)) as db:
            approval_intent.initialize(db)
            db.execute('CREATE TABLE credentials(id BLOB,operator TEXT)')
            db.execute('CREATE TABLE recorded_approvals(request_id TEXT,operator TEXT,fingerprint TEXT,credential_id BLOB,approved_at INTEGER)');db.commit()
        self.cfg=dict(version=1,units=['recover-btc-v3-demo.service'],configurations={},databases={},cleanup={},approval_database=str(self.path))
        self.host=Host(self.cfg,self.root,connect_approval=lambda:sqlite3.connect(self.path));self.host.operator='alice'
        # Handler/effect tests use ledger fixtures only. Independent cryptographic
        # verification is exercised separately with real signed assertions.
        self.host.records=lambda:[]
        self.host.passkeys=lambda:Mock(approved=lambda *_:True)
        self.host.lock=lambda:nullcontext()
        self.state=dict(LoadState='loaded',ActiveState='active',SubState='running',MainPID='100',NRestarts='0')
        self.addCleanup(patch.stopall)
        patch.object(h,'service_state',side_effect=lambda _:self.state.copy()).start()
        patch.object(h,'trusted',side_effect=Path).start();patch.object(h,'trusted_directory',side_effect=Path).start()

    def request(self,operation,args):
        plan=self.host.plan(operation,args)['plan_digest']
        with closing(sqlite3.connect(self.path)) as db:
            rid,fp=approval_intent.create(db,self.policy,'alice','admin_operation',dict(operation=operation,arguments=args,plan_digest=plan))
            db.execute('INSERT INTO credentials VALUES (?,?)',(b'fixture','alice'))
            db.execute('INSERT INTO recorded_approvals VALUES (?,?,?,?,?)',(rid,'alice',fp,b'fixture',int(time.time())));db.commit()
        return dict(operation=operation,arguments=args,plan_digest=plan,request_id=rid,fingerprint=fp)

    def test_exact_service_approval_effect_and_root_receipt_replay_denial(self):
        args=dict(service='recover-btc-v3-demo.service',action='restart');request=self.request('host_service',args)
        def effect(argv,**kwargs):
            self.assertEqual(argv,['/usr/bin/systemctl','restart','--',args['service']]);self.state['MainPID']='101'
        with patch.object(h,'run',side_effect=effect) as run:
            result=self.host.execute(**request)
            self.assertTrue(result['postcondition_verified']);self.assertEqual(result['after']['MainPID'],'101')
            self.assertTrue(result['host_receipt_recorded'])
            self.assertEqual(self.host.status(request['request_id'],request['fingerprint']),result)
            self.assertLessEqual(result['root_claimed_at'],result['root_completed_at'])
            self.assertEqual(self.host.status(request['request_id'],'0'*64)['status'],'not_claimed')
            # A repeated request must never invoke the host effect again.
            with self.assertRaises((PermissionError,sqlite3.IntegrityError)):self.host.execute(**request)
            self.assertEqual(run.call_count,1)

    def test_registered_handler_without_public_verifier_is_not_ready(self):
        report=self.host.capabilities()
        self.assertTrue(report['root_controller_connected'])
        self.assertFalse(report['public_verifier_ready'])
        self.assertEqual(report['status'],'provisioning_required')
        self.assertEqual(report['configured_mutation_kinds'],['host_service'])

    def test_changed_plan_foreign_service_and_wrong_fingerprint_are_denied(self):
        args=dict(service='recover-btc-v3-demo.service',action='stop');request=self.request('host_service',args)
        with self.assertRaises(PermissionError):self.host.execute(**dict(request,fingerprint='0'*64))
        self.assertFalse((self.root/'receipts.sqlite').exists())
        self.state['MainPID']='900'
        with patch.object(self.host,'effect') as effect:
            result=self.host.execute(**request)
        self.assertEqual((result['status'],result['execution_effect'],result['reason']),('failed','none','precondition_failed'))
        self.assertTrue(result['host_receipt_recorded']);effect.assert_not_called()
        self.assertEqual(self.host.status(request['request_id'],request['fingerprint']),result)
        with self.assertRaises(sqlite3.IntegrityError):self.host.execute(**request)
        for name in ('ssh.service','recover-gold-v2-mark-demo.service'):
            with self.assertRaises((ValueError,PermissionError)):self.host.plan('host_service',dict(service=name,action='stop'))

    def test_authorized_preflight_error_records_no_effect_without_sensitive_details(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='restart'))
        with patch.object(self.host,'plan',side_effect=FileNotFoundError('synthetic-private-path')), \
             patch.object(self.host,'effect') as effect:
            result=self.host.execute(**request)
        effect.assert_not_called()
        self.assertEqual((result['status'],result['execution_effect']),('failed','none'))
        self.assertTrue(result['host_receipt_recorded'])
        self.assertNotIn('synthetic-private-path',str(result))

    def test_expired_or_missing_passkey_is_denied(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='stop'))
        with patch.object(approval_intent.time,'time',return_value=int(time.time())+301):
            with self.assertRaises(ValueError):self.host.execute(**request)
        with closing(sqlite3.connect(self.path)) as db:db.execute('DELETE FROM recorded_approvals');db.commit()
        with self.assertRaises(PermissionError):self.host.execute(**request)

    def test_failed_restart_postcondition_is_not_success(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='restart'))
        with patch.object(h,'run'):
            result=self.host.execute(**request)
        self.assertEqual(result['status'],'failed');self.assertFalse(result['postcondition_verified'])

    def test_interrupted_effect_is_durably_unknown_and_not_retried(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='stop'))
        with patch.object(self.host,'effect',side_effect=KeyboardInterrupt()) as run:
            with self.assertRaises(KeyboardInterrupt):self.host.execute(**request)
            with closing(sqlite3.connect(self.root/'receipts.sqlite')) as db:
                self.assertIsNone(db.execute('SELECT result FROM claims').fetchone()[0])
            observed=self.host.status(request['request_id'],request['fingerprint'])
            self.assertEqual(observed['status'],'unknown');self.assertIsNone(observed['root_completed_at'])
            with self.assertRaises(sqlite3.IntegrityError):self.host.execute(**request)
            self.assertEqual(run.call_count,1)

    def test_legacy_claim_migration_preserves_history_and_never_invents_operator(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='stop'))
        path=self.root/'receipts.sqlite'
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE claims(request_id TEXT PRIMARY KEY,fingerprint TEXT NOT NULL,operation TEXT NOT NULL,claimed_at INTEGER NOT NULL,result TEXT)')
            db.execute('INSERT INTO claims VALUES (?,?,?,?,?)',(request['request_id'],request['fingerprint'],'host_service',1,None));db.commit()
        self.assertEqual(self.host.status(request['request_id'],request['fingerprint'])['status'],'legacy_receipt_unattributed')
        self.assertEqual(self.host.status('0'*64,'1'*64)['status'],'not_claimed')
        with patch.object(self.host,'effect') as effect:
            with self.assertRaises(sqlite3.IntegrityError):self.host.execute(**request)
            effect.assert_not_called()
        observed=self.host.status(request['request_id'],request['fingerprint'])
        self.assertEqual(observed['status'],'legacy_receipt_unattributed');self.assertTrue(observed['root_claim_recorded'])
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('SELECT operator,completed_at,result FROM claims').fetchall(),[(None,None,None)])

    @unittest.skipUnless(os.name=='posix','POSIX atomic root configuration publication')
    def test_configuration_backup_preserves_unrelated_values_without_exposure(self):
        path=self.root/'config.json';path.write_text(json.dumps(dict(interval=60,unrelated='preserve-me')));os.chmod(path,0o600)
        self.cfg['configurations']['btc-runtime']=dict(path=str(path),values=dict(interval=[30,60]))
        request=self.request('host_configure',dict(resource='btc-runtime',patch_json='{"interval":30}'))
        result=self.host.execute(**request)
        self.assertTrue(result['postcondition_verified']);self.assertFalse(result['reload_performed'])
        self.assertEqual(json.loads(path.read_text()),dict(interval=30,unrelated='preserve-me'))
        self.assertNotIn('preserve-me',json.dumps(result));self.assertEqual((self.root/'artifacts'/result['backup']).stat().st_mode&0o777,0o600)

    def test_configuration_rejects_secret_fields_duplicate_keys_and_unapproved_values(self):
        for raw in ('{"api_key":"value"}','{"interval":30,"interval":60}','{"interval":NaN}','{"interval":{"nested":3}}'):
            with self.assertRaises(ValueError):patch_document(raw)
        path=self.root/'config.json';path.write_text('{"interval":60}')
        self.cfg['configurations']['btc-runtime']=dict(path=str(path),values=dict(interval=[30,60]))
        for raw in ('{"interval":31}','{"interval":true}','{"different":30}'):
            with self.assertRaises(PermissionError):self.host.plan('host_configure',dict(resource='btc-runtime',patch_json=raw))

    def test_backup_has_integrity_and_private_artifact_receipt(self):
        path=self.root/'snapshot.sqlite'
        with closing(sqlite3.connect(path)) as db:db.execute('CREATE TABLE evidence(value TEXT)');db.commit()
        self.cfg['databases']['btc-snapshot']=str(path)
        result=self.host.execute(**self.request('host_database_backup',dict(resource='btc-snapshot')))
        self.assertEqual(result['execution_effect'],'database_backed_up');self.assertTrue(result['postcondition_verified'])
        if os.name=='posix':self.assertEqual((self.root/'artifacts'/result['artifact']).stat().st_mode&0o777,0o600)

    @unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:1)()==0,'root-owned retention files')
    def test_retention_is_age_bounded_and_preserves_fresh_files(self):
        directory=self.root/'cache';directory.mkdir();old=directory/'old';old.write_text('expired');fresh=directory/'fresh';fresh.write_text('keep')
        os.utime(old,(time.time()-90000,time.time()-90000))
        self.cfg['cleanup']['build-cache']=dict(path=str(directory),minimum_age_seconds=86400)
        result=self.host.execute(**self.request('host_cleanup',dict(profile='build-cache')))
        self.assertEqual(result['removed_files'],1);self.assertFalse(old.exists());self.assertTrue(fresh.exists())


class HostDiagnosticTests(unittest.TestCase):
    def test_denial_logs_code_location_without_sensitive_details(self):
        import io
        from contextlib import redirect_stderr
        import struct
        channel=Mock()
        channel.getsockopt.return_value=struct.pack('3i',123,456,789)
        stderr=io.StringIO()
        secret='synthetic-sensitive-marker'
        with patch('approval_rollback_ipc.read',return_value={'method':'capabilities'}), \
                patch.object(h.Host,'capabilities',side_effect=PermissionError(secret)), \
                redirect_stderr(stderr):
            h.serve(channel,{},'alice',456)
        logged=stderr.getvalue()
        self.assertIn('PermissionError',logged)
        self.assertIn('host_operations.py:',logged)
        self.assertIn(':serve',logged)
        self.assertNotIn(secret,logged)
        payload=json.loads(channel.sendall.call_args.args[0])
        self.assertEqual(payload,{'error':'host_operation_denied_or_unconfirmed','error_type':'PermissionError'})
        self.assertNotIn(secret,json.dumps(payload))


if __name__=='__main__':unittest.main()
