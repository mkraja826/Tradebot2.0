"""New signer provisioning on a disposable host; no production paths or keys."""
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import Mock,patch

ENABLED=(sys.platform=='linux' and os.geteuid()==0 and
         os.environ.get('RECOVER_SHELL_SYSTEMD_TESTS')=='1')


@unittest.skipUnless(ENABLED,'opt-in disposable root host with dedicated signer account required')
class SignerInstallTests(unittest.TestCase):
    def setUp(self):
        import install_bootstrap_rollback as installer
        from test_shell_bootstrap_upgrade import BootstrapUpgradeTests
        self.installer=installer
        self.f=BootstrapUpgradeTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.base.chmod(0o755)
        self.candidate=self.f.base/'candidate';self.candidate.mkdir(mode=0o755)
        for name,data in self.f.files(self.f.new).items():(self.candidate/name).write_bytes(data)
        self.keys=self.f.base/'keys';self.keys.mkdir(mode=0o755)
        self.state=self.f.base/'private';self.config=self.f.base/'config';self.public=self.keys/'rollback.pub'

    def provision(self,**changes):
        args=dict(candidate=self.candidate,archive=self.f.raw,manifest=self.f.manifest,signature=self.f.signature,
                  release_key=self.f.public,key_pin=hashlib.sha256(self.f.public).hexdigest(),commit=self.f.new,
                  target=self.f.target,operator='fixture-owner',state=self.state,config=self.config,public_path=self.public)
        args.update(changes);return self.installer.provision(**args)

    def test_private_uid_key_empty_ledger_public_permissions_and_no_overwrite(self):
        import pwd
        old=os.umask(0o077)
        try:result=self.provision()
        finally:os.umask(old)
        uid=pwd.getpwnam('recover-rollback').pw_uid
        self.assertEqual(result['signer_uid'],uid)
        self.assertFalse(result['private_key_exported']);self.assertFalse(result['services_started'])
        self.assertFalse(result['owner_policy_changed']);self.assertFalse(result['ssh_access_created'])
        self.assertEqual(self.state.stat().st_uid,uid)
        self.assertEqual((self.state/'signing.key').stat().st_uid,uid)
        self.assertEqual((self.state/'signing.key').stat().st_mode&0o777,0o600)
        self.assertEqual(self.public.stat().st_uid,0)
        self.assertEqual(self.public.stat().st_mode&0o777,0o644)
        self.assertEqual(self.config.stat().st_mode&0o777,0o755)
        self.assertEqual((self.config/'policy.json').stat().st_mode&0o777,0o644)
        self.assertEqual(hashlib.sha256(self.public.read_bytes()).hexdigest(),result['public_key_sha256'])
        with sqlite3.connect(self.state/'approvals.sqlite') as db:
            self.assertEqual(db.execute('PRAGMA quick_check').fetchone(),('ok',))
            for table in ('credentials','recorded_approvals','admin_intents','execution_claims'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
        original=self.public.read_bytes()
        with self.assertRaises(FileExistsError):self.provision()
        self.assertEqual(self.public.read_bytes(),original)

    def test_bad_signature_wrong_vm_and_bad_pin_precede_identity_or_file_changes(self):
        from cryptography.exceptions import InvalidSignature
        account=Mock(side_effect=AssertionError('no account mutation before verification'))
        for changes,error in ((dict(signature=b'x'*64),InvalidSignature),
                              (dict(target=dict(self.f.target,instance_id='2')),PermissionError),
                              (dict(key_pin='0'*64),PermissionError)):
            with self.subTest(changes=changes):
                with self.assertRaises(error):self.provision(account=account,**changes)
        account.assert_not_called();self.assertFalse(self.state.exists());self.assertFalse(self.public.exists())

    def test_partial_private_state_is_preserved_and_never_silently_reinitialized(self):
        real=self.installer.write_new
        def fail_policy(path,*args,**kwargs):
            if path==self.config/'policy.json':raise OSError('injected provisioning interruption')
            return real(path,*args,**kwargs)
        with patch.object(self.installer,'write_new',side_effect=fail_policy):
            with self.assertRaises(OSError):self.provision()
        self.assertTrue((self.state/'signing.key').exists())
        self.assertFalse(self.public.exists())
        metadata=(self.state/'signing.key').stat()
        with self.assertRaises(FileExistsError):self.provision()
        after=(self.state/'signing.key').stat()
        self.assertEqual((metadata.st_dev,metadata.st_ino),(after.st_dev,after.st_ino))

    def test_existing_public_symlink_and_modified_candidate_are_denied(self):
        self.public.symlink_to(self.f.base/'nonexistent')
        with self.assertRaises(FileExistsError):self.provision()
        self.public.unlink();(self.candidate/'fixture.py').write_bytes(b'# altered code\n')
        with self.assertRaises(PermissionError):self.provision()
        self.assertFalse(self.state.exists())


@unittest.skipUnless(sys.platform=='linux','Linux service identity validation required')
class SignerAccountProfileTests(unittest.TestCase):
    def check(self,*,home='/var/lib/recover-rollback',shell='/usr/sbin/nologin',
              groups=(983,),locked='L',processes=''):
        import install_bootstrap_rollback as installer
        from types import SimpleNamespace
        account=SimpleNamespace(pw_name='recover-rollback',pw_uid=993,pw_gid=983,
                                pw_dir=home,pw_shell=shell)
        responses=[SimpleNamespace(stdout='recover-rollback '+locked+' metadata'),
                   SimpleNamespace(stdout=processes)]
        with patch.object(installer.pwd,'getpwnam',return_value=account),\
             patch.object(installer.os,'getgrouplist',return_value=list(groups)),\
             patch.object(installer.subprocess,'run',side_effect=responses) as run:
            result=installer.signer_account()
            self.assertEqual(run.call_count,2)
            self.assertTrue(all(call.args[0][0] in ('/usr/bin/passwd','/usr/bin/ps')
                                for call in run.call_args_list))
            return result

    def test_exact_existing_state_home_and_nonexistent_home_are_reused_without_account_mutation(self):
        for home in ('/var/lib/recover-rollback','/nonexistent'):
            with self.subTest(home=home):self.assertEqual(self.check(home=home).pw_dir,home)

    def test_other_homes_interactive_shell_extra_groups_unlocked_or_live_identity_denied(self):
        for changes in (dict(home='/home/support'),dict(home='/var/lib/other'),
                        dict(shell='/bin/bash'),dict(groups=(983,27)),
                        dict(locked='P'),dict(processes='123\n')):
            with self.subTest(changes=changes):
                with self.assertRaises(PermissionError):self.check(**changes)


@unittest.skipUnless(sys.platform=='linux','Linux protected bootstrap entry points required')
class IsolatedEntrypointTests(unittest.TestCase):
    def test_actual_isolated_python_cli_imports_without_source_cwd_or_pythonpath(self):
        import subprocess
        for name in ('bootstrap_upgrade.py','bootstrap_rollback.py','bootstrap_rollback_client.py','install_bootstrap_rollback.py'):
            with self.subTest(name=name):
                path=Path(__file__).resolve().with_name(name)
                result=subprocess.run([sys.executable,'-I','-B',str(path),'--help'],cwd='/',
                                      capture_output=True,text=True,timeout=20)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn('usage:',result.stdout)


if __name__=='__main__':unittest.main()
