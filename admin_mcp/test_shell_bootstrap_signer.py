"""Opt-in disposable host: real distinct-UID IPC, signature and root exchange."""
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import sys
import time
import unittest
from unittest.mock import patch

ENABLED=(sys.platform=='linux' and os.geteuid()==0 and
         os.environ.get('RECOVER_SHELL_SYSTEMD_TESTS')=='1')


@unittest.skipUnless(ENABLED,'opt-in disposable root host with dedicated CI accounts required')
class BootstrapSignerIntegrationTests(unittest.TestCase):
    def test_distinct_uid_owner_claim_drives_verified_bootstrap_rollback(self):
        import pwd
        import approval_intent,approval_execution
        import connector_authorization
        import bootstrap_rollback
        import bootstrap_rollback_client
        import bootstrap_upgrade
        from approval_rollback_ipc import serve,protected_call
        from approval_rollback_service import protected_database
        from test_shell_bootstrap_upgrade import BootstrapUpgradeTests
        fixture=BootstrapUpgradeTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.base.chmod(0o755);fixture.activate()
        signer=pwd.getpwnam('recover-rollback');client=pwd.getpwnam('recover-approval')
        self.assertGreater(signer.pw_uid,0);self.assertGreater(client.pw_uid,0)
        self.assertNotEqual(signer.pw_uid,client.pw_uid)
        private=fixture.base/'signer-private';private.mkdir(mode=0o700)
        database=private/'approvals.sqlite'
        with sqlite3.connect(database) as db:
            approval_intent.initialize(db);approval_execution.initialize(db)
        database.chmod(0o600);os.chown(database,signer.pw_uid,signer.pw_gid)
        os.chown(private,signer.pw_uid,signer.pw_gid)
        runtime=fixture.base/'signer-runtime';runtime.mkdir(mode=0o750)
        os.chown(runtime,signer.pw_uid,client.pw_gid)
        path=str(runtime/'signer.sock')
        grant=dict(version=1,mode='authenticated_connector',operator='fixture-owner',
                   actions=[bootstrap_rollback.ACTION],not_before=int(time.time())-1,
                   machine_id='isolated-fixture',transport_evidence_sha256='a'*64)
        policy=dict(operators=['fixture-owner'],allowed_actions=[bootstrap_rollback.ACTION])
        ready_read,ready_write=os.pipe()
        server=os.fork()
        if server==0:
            os.close(ready_read)
            try:
                os.setgroups([signer.pw_gid,client.pw_gid]);os.setgid(signer.pw_gid);os.setuid(signer.pw_uid)
                bootstrap_rollback.ROOT=str(fixture.base)
                # Only trusted owner policy loading is a fixture. Peer UID,
                # protected SQLite, exact intent, one-use claim and signature
                # are the real production implementation.
                with patch('connector_authorization.load',return_value=grant):
                    with socket.socket(socket.AF_UNIX) as listener:
                        listener.bind(path);os.chown(path,-1,client.pw_gid);os.chmod(path,0o660);listener.listen(4)
                        os.write(ready_write,b'R');os.close(ready_write)
                        serve(listener,database.as_uri()+'?mode=rw',policy,fixture.undo.private_bytes_raw(),
                              client.pw_uid,connection_factory=lambda:protected_database(private,signer.pw_uid))
            finally:os._exit(1)
        os.close(ready_write)
        def stop_server():
            try:os.kill(server,signal.SIGTERM)
            except ProcessLookupError:pass
            try:os.waitpid(server,0)
            except ChildProcessError:pass
        self.addCleanup(stop_server)
        import select
        try:
            self.assertTrue(select.select([ready_read],[],[],15)[0],'signer did not become ready')
            self.assertEqual(os.read(ready_read,1),b'R')
        finally:os.close(ready_read)
        # Root is not the configured socket client. Real SO_PEERCRED rejects it.
        with self.assertRaises((ValueError,OSError)):
            protected_call(path,signer.pw_uid,dict(op='bootstrap_request',operator='fixture-owner',parameters={}))
        record=bootstrap_upgrade.reconcile(fixture.base)['journal']
        scope=dict(root=str(fixture.base),from_commit=fixture.new,commit_sha=fixture.old,
                   from_manifest_sha256=record['target_manifest'],to_manifest_sha256=record['source_manifest'],
                   target=fixture.target)
        response_read,response_write=os.pipe()
        caller=os.fork()
        if caller==0:
            os.close(response_read)
            try:
                os.setgroups([client.pw_gid]);os.setgid(client.pw_gid);os.setuid(client.pw_uid)
                bootstrap_rollback.ROOT=str(fixture.base);bootstrap_rollback_client.SOCKET=path
                response=bootstrap_rollback_client.request('fixture-owner',scope)
                os.write(response_write,json.dumps(response).encode());os.close(response_write)
                os._exit(0)
            except BaseException:os._exit(1)
        os.close(response_write)
        status=None
        try:
            self.assertTrue(select.select([response_read],[],[],15)[0],'client did not return authorization')
            raw=os.read(response_read,8193)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                done,observed=os.waitpid(caller,os.WNOHANG)
                if done:status=observed;break
                time.sleep(.02)
        finally:
            os.close(response_read)
            # No test process survives a timeout or assertion failure.
            if status is None:
                try:os.kill(caller,signal.SIGTERM)
                except ProcessLookupError:pass
                _,status=os.waitpid(caller,0)
        self.assertEqual(os.waitstatus_to_exitcode(status),0)
        response=json.loads(raw)
        result=bootstrap_upgrade.rollback(fixture.base,bootstrap_upgrade.canonical(response['authorization']),
            bytes.fromhex(response['signature']),fixture.rollback_public,fixture.public,fixture.target)
        self.assertEqual(result['status'],'rolled_back')
        self.assertEqual(bootstrap_upgrade.inventory(fixture.base/'bootstrap')[0],fixture.old)
        with sqlite3.connect(database) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM admin_intents').fetchone()[0],1)
        with self.assertRaises(PermissionError):
            bootstrap_upgrade.rollback(fixture.base,bootstrap_upgrade.canonical(response['authorization']),
                bytes.fromhex(response['signature']),fixture.rollback_public,fixture.public,fixture.target)

    def test_offline_signer_uses_existing_private_identity_without_socket_or_restart(self):
        import pwd
        import select
        import approval_intent,approval_execution
        import approval_audit_chain,approval_rollback_service,connector_authorization
        import bootstrap_rollback,bootstrap_upgrade
        from test_shell_bootstrap_upgrade import BootstrapUpgradeTests
        fixture=BootstrapUpgradeTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.base.chmod(0o755);fixture.activate()
        signer=pwd.getpwnam('recover-rollback')
        private=fixture.base/'private';private.mkdir(mode=0o700)
        database=private/'approvals.sqlite'
        with sqlite3.connect(database) as db:
            approval_intent.initialize(db);approval_execution.initialize(db)
        keyfile=private/'signing.key';keyfile.write_bytes(fixture.undo.private_bytes_raw())
        for path in (database,keyfile):path.chmod(0o600);os.chown(path,signer.pw_uid,signer.pw_gid)
        os.chown(private,signer.pw_uid,signer.pw_gid)
        config=fixture.base/'config';config.mkdir(mode=0o755)
        policy=dict(operators=['fixture-owner'],allowed_actions=[bootstrap_rollback.ACTION])
        (config/'policy.json').write_text(json.dumps(policy));(config/'policy.json').chmod(0o644)
        grant=dict(version=1,mode='authenticated_connector',operator='fixture-owner',
                   actions=[bootstrap_rollback.ACTION],not_before=int(time.time())-1,
                   machine_id='fixture',transport_evidence_sha256='a'*64)
        record=bootstrap_upgrade.reconcile(fixture.base)['journal']
        scope=dict(root=str(fixture.base),from_commit=fixture.new,commit_sha=fixture.old,
                   from_manifest_sha256=record['target_manifest'],to_manifest_sha256=record['source_manifest'],target=fixture.target)
        reader,writer=os.pipe();child=os.fork()
        if child==0:
            os.close(reader)
            try:
                os.setgroups([signer.pw_gid]);os.setgid(signer.pw_gid);os.setuid(signer.pw_uid)
                bootstrap_rollback.ROOT=str(fixture.base)
                with patch('connector_authorization.load',return_value=grant):
                    response=bootstrap_rollback.offline_issue('fixture-owner',scope,state=private,config=config)
                os.write(writer,json.dumps(response).encode());os.close(writer);os._exit(0)
            except BaseException:os._exit(1)
        os.close(writer);status=None
        try:
            self.assertTrue(select.select([reader],[],[],15)[0],'offline signer did not return')
            raw=os.read(reader,8193)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                done,observed=os.waitpid(child,os.WNOHANG)
                if done:status=observed;break
                time.sleep(.02)
        finally:
            os.close(reader)
            if status is None:
                try:os.kill(child,signal.SIGTERM)
                except ProcessLookupError:pass
                _,status=os.waitpid(child,0)
        self.assertEqual(os.waitstatus_to_exitcode(status),0)
        response=json.loads(raw)
        result=bootstrap_upgrade.rollback(fixture.base,bootstrap_upgrade.canonical(response['authorization']),
            bytes.fromhex(response['signature']),fixture.rollback_public,fixture.public,fixture.target)
        self.assertEqual(result['status'],'rolled_back')
        with sqlite3.connect(database) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],1)
        # Private key remains under the legitimate independent signer identity.
        self.assertEqual(keyfile.stat().st_uid,signer.pw_uid)
        self.assertEqual(keyfile.stat().st_mode & 0o777,0o600)


if __name__=='__main__':unittest.main()
