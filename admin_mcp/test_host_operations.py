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
        # Use only fixture authorization; never read the host's real owner grant.
        patch('connector_authorization.load',return_value=None).start()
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

    def test_gold_host_claim_binds_exact_arguments_before_effect(self):
        from admin_operation_spec import digest
        from gold_control_backend import verify_host_claim
        args=dict(commit_sha='a'*40,manifest_sha256='b'*64,state_digest='c'*64)
        with patch.object(self.host,'gold_control_plan',return_value={'fixture':'ready'}):
            request=self.request('gold_entry_pause',args)
            def effect(action,**kwargs):
                exact={k:kwargs[k] for k in args}
                with patch('gold_control_backend.trusted',side_effect=Path):
                    self.assertTrue(verify_host_claim(kwargs['request_id'],kwargs['fingerprint'],action,exact,ledger=self.root/'receipts.sqlite'))
                    self.assertFalse(verify_host_claim(kwargs['request_id'],kwargs['fingerprint'],action,dict(exact,state_digest='d'*64),ledger=self.root/'receipts.sqlite'))
                return dict(status='succeeded',execution_effect='entry_pause_verified',postcondition_verified=True)
            with patch('gold_control_client.Control.execute',side_effect=effect):
                result=self.host.execute(**request)
            self.assertTrue(result['postcondition_verified'])
            with closing(sqlite3.connect(self.root/'receipts.sqlite')) as db:
                self.assertEqual(db.execute('SELECT arguments_digest FROM claims').fetchone()[0],digest(dict(operation='gold_entry_pause',arguments=args)))

    def test_gold_registration_host_receipt_status(self):
        with patch('gold_release_registry.Registry.register',return_value=dict(status='registered_review',registered=True,integrity_verified=True,execution_effect='review_candidate_registered')):
            result=self.host.effect('gold_release_register',dict(commit_sha='a'*40,manifest_sha256='b'*64))
        self.assertEqual(result['status'],'succeeded')
        self.assertEqual(result['review_status'],'registered_review')
        self.assertTrue(result['postcondition_verified'])

    def test_registered_handler_without_public_verifier_is_not_ready(self):
        report=self.host.capabilities()
        self.assertTrue(report['root_controller_connected'])
        self.assertFalse(report['public_verifier_ready'])
        self.assertEqual(report['status'],'provisioning_required')
        self.assertEqual(report['configured_mutation_kinds'],['host_service'])

    def test_changed_plan_foreign_service_and_wrong_fingerprint_are_denied(self):
        args=dict(service='recover-btc-v3-demo.service',action='stop');request=self.request('host_service',args)
        with self.assertRaises(PermissionError):self.host.execute(**dict(request,fingerprint='0'*64))
        self.state['MainPID']='900'
        with self.assertRaises(PermissionError):self.host.execute(**request)
        for name in ('ssh.service','recover-gold-v2-mark-demo.service'):
            with self.assertRaises((ValueError,PermissionError)):self.host.plan('host_service',dict(service=name,action='stop'))

    def test_expired_or_missing_passkey_is_denied(self):
        request=self.request('host_service',dict(service='recover-btc-v3-demo.service',action='stop'))
        with patch.object(approval_intent.time,'time',return_value=int(time.time())+301):
            with self.assertRaises(ValueError):self.host.execute(**request)
        with closing(sqlite3.connect(self.path)) as db:db.execute('DELETE FROM recorded_approvals');db.commit()
        with self.assertRaises(PermissionError):self.host.execute(**request)

    def test_diagnostics_ignore_empty_structured_error_fields(self):
        lines=['{"error_type":null,"status":"ok","timeout_error_type":""}',
               '{"account_snapshot_error_type":"TimeoutException","status":"failed"}',
               'unstructured disk full error']
        with patch.object(h,'run',return_value=Mock(stdout="\n".join(lines))):
            report=self.host.diagnostics(self.cfg['units'][0])
        self.assertEqual(report['structured_lines'],2)
        self.assertEqual(report['counts'],{'error':2,'exception':1,'timeout':1,'failed':1,'disk full':1})
        self.assertEqual(report['execution_effect'],'none')

    def test_diagnostics_scope_unchanged(self):
        with patch.object(h,'run') as run:
            with self.assertRaises(ValueError):
                self.host.diagnostics('ssh.service')
            run.assert_not_called()

    def test_oneshot_postcondition_requires_new_completed_invocation(self):
        service='tb2-gold-qa-export.service'
        self.cfg['units']=[service]
        before=dict(Type='oneshot',ActiveState='inactive',MainPID='0',
                    ExecMainStartTimestampMonotonic='100',ExecMainExitTimestampMonotonic='120',
                    Result='success',ExecMainStatus='0')
        for updates,expected in (
            ({'ExecMainStartTimestampMonotonic':'200','ExecMainExitTimestampMonotonic':'220'},True),
            ({},False),
            ({'ExecMainStartTimestampMonotonic':'200','ExecMainExitTimestampMonotonic':'120'},False),
            ({'ExecMainStartTimestampMonotonic':'200','ExecMainExitTimestampMonotonic':'220','ExecMainStatus':'1'},False),
            ({'ExecMainStartTimestampMonotonic':'200','ExecMainExitTimestampMonotonic':'220','ActiveState':'failed'},False),
        ):
            with self.subTest(updates=updates):
                with patch.object(h,'service_state',side_effect=[before,dict(before,**updates)]), patch.object(h,'run'):
                    result=self.host.effect('host_service',dict(service=service,action='restart'))
                self.assertEqual(result['postcondition_verified'],expected)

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
            self.assertEqual(db.execute('SELECT operator,completed_at,result,arguments_digest FROM claims').fetchall(),[(None,None,None,None)])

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


if __name__=='__main__':unittest.main()
