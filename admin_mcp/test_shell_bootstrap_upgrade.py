"""Disposable root filesystem tests; never touches installed Admin paths."""
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
if sys.platform=='linux':import bootstrap_upgrade as upgrade


@unittest.skipUnless(sys.platform=='linux' and os.geteuid()==0,'disposable root Linux filesystem required')
class BootstrapUpgradeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='recover-bootstrap-test-',dir='/var/lib')
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)
        self.old='a'*40;self.new='b'*40
        self.key=Ed25519PrivateKey.generate();self.undo=Ed25519PrivateKey.generate()
        self.public=self.key.public_key().public_bytes_raw()
        self.rollback_public=self.undo.public_key().public_bytes_raw()
        self.target=dict(project='fixture',zone='fixture',instance='fixture',instance_id='1')
        old=self.files(self.old)
        root=self.base/'bootstrap';root.mkdir()
        for name,data in old.items():(root/name).write_bytes(data)
        self.old_manifest=upgrade.sha(old['PACKAGE-SHA256.json'])
        self.raw,self.manifest=self.package(self.new,1)
        self.signature=self.key.sign(upgrade.DOMAIN+self.manifest)

    def files(self,commit):
        values={'BUILD-REVISION.json':upgrade.canonical(dict(commit=commit,source='committed_git_objects')),
                'fixture.py':b'# inert committed fixture\n'}
        values['PACKAGE-SHA256.json']=upgrade.canonical({n:upgrade.sha(v) for n,v in values.items()})
        return values

    def package(self,commit,sequence):
        files=self.files(commit);stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode='w:gz') as archive:
            for name,data in files.items():
                item=tarfile.TarInfo(upgrade.PREFIX+name);item.size=len(data)
                archive.addfile(item,io.BytesIO(data))
        raw=stream.getvalue()
        manifest=upgrade.canonical(dict(version=1,commit=commit,sequence=sequence,
            archive_sha256=upgrade.sha(raw),package_sha256=upgrade.sha(files['PACKAGE-SHA256.json']),target=self.target))
        return raw,manifest

    def activate(self,**changes):
        args=dict(base=self.base,raw=self.raw,manifest=self.manifest,signature=self.signature,
                  key=self.public,target=self.target,source=self.old,source_manifest=self.old_manifest)
        args.update(changes);return upgrade.activate(**args)

    def authorization(self,**changes):
        auth=dict(root=str(self.base),**{'from':self.new,'to':self.old},nonce='c'*64,created=100,expires=200,target=self.target)
        auth.update(from_manifest_sha256=json.loads(self.manifest)['package_sha256'],to_manifest_sha256=self.old_manifest)
        auth.update(changes);raw=upgrade.canonical(auth)
        return raw,self.undo.sign(upgrade.ROLLBACK_DOMAIN+raw)

    def rollback(self,**changes):
        raw,signature=self.authorization(**changes)
        return upgrade.rollback(self.base,raw,signature,self.rollback_public,self.public,self.target,now=150)

    def test_signed_exchange_and_independently_authorized_rollback(self):
        result=self.activate()
        self.assertEqual(result['status'],'completed')
        self.assertEqual(upgrade.inventory(self.base/'bootstrap')[0],self.new)
        self.assertEqual(upgrade.inventory(self.base/result['backup'])[0],self.old)
        self.assertFalse(upgrade.reconcile(self.base)['reconciliation_required'])
        self.assertEqual(self.rollback()['status'],'rolled_back')
        self.assertEqual(upgrade.inventory(self.base/'bootstrap')[0],self.old)
        with self.assertRaises(PermissionError):self.rollback()

    def test_new_bootstrap_is_readable_by_unprivileged_service_identity(self):
        self.base.chmod(0o755)
        self.activate()
        result=subprocess.run(['runuser','-u','nobody','--',sys.executable,'-I','-B','-c',
            'from pathlib import Path; import sys; print(Path(sys.argv[1]).read_text(),end="")',
            str(self.base/'bootstrap/fixture.py')],capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,'# inert committed fixture\n')

    def test_bad_signature_wrong_vm_and_wrong_source_leave_original(self):
        from cryptography.exceptions import InvalidSignature
        with self.assertRaises(InvalidSignature):self.activate(signature=b'x'*64)
        with self.assertRaises(PermissionError):self.activate(target=dict(self.target,instance_id='2'))
        with self.assertRaises(PermissionError):self.activate(source='c'*40)
        self.assertEqual(upgrade.inventory(self.base/'bootstrap')[0],self.old)
        self.assertFalse((self.base/'.bootstrap-upgrade.json').exists())

    def test_tampered_archive_and_installed_code_rejected(self):
        with self.assertRaises(ValueError):self.activate(raw=self.raw+b'x')
        (self.base/'bootstrap/fixture.py').write_bytes(b'# changed\n')
        with self.assertRaises(PermissionError):self.activate()

    def test_signed_archive_symlink_and_traversal_rejected(self):
        for path,kind in (('fixture.py',tarfile.SYMTYPE),('../escape',tarfile.REGTYPE),
                          ('fixture.py',tarfile.LNKTYPE)):
            with self.subTest(path=path,kind=kind):
                stream=io.BytesIO()
                with tarfile.open(fileobj=stream,mode='w:gz') as archive:
                    member=tarfile.TarInfo(upgrade.PREFIX+path);member.type=kind
                    member.linkname='/etc/hostname';archive.addfile(member)
                raw=stream.getvalue();spec=json.loads(self.manifest);spec['archive_sha256']=upgrade.sha(raw)
                manifest=upgrade.canonical(spec)
                with self.assertRaises(ValueError):
                    self.activate(raw=raw,manifest=manifest,signature=self.key.sign(upgrade.DOMAIN+manifest))

    def test_sequence_replay_after_rollback_is_denied(self):
        self.activate();self.rollback()
        with self.assertRaises(PermissionError):self.activate()

    def test_failed_exchange_is_durable_unknown_and_never_retried(self):
        with patch('bootstrap_upgrade.exchange',side_effect=OSError('fixture failure')):
            with self.assertRaises(OSError):self.activate()
        state=upgrade.reconcile(self.base)
        self.assertEqual(state['current_commit'],self.old)
        self.assertTrue(state['reconciliation_required'])
        with self.assertRaises(PermissionError):self.activate()

    def test_post_exchange_fsync_failure_requires_reconciliation(self):
        real=upgrade.sync_directory
        def fail_after_exchange(path):
            if Path(path)==self.base and upgrade.inventory(self.base/'bootstrap')[0]==self.new:
                raise OSError('injected parent directory fsync failure')
            return real(path)
        with patch('bootstrap_upgrade.sync_directory',side_effect=fail_after_exchange):
            with self.assertRaises(OSError):self.activate()
        state=upgrade.reconcile(self.base)
        self.assertEqual(state['current_commit'],self.new)
        self.assertEqual(state['journal']['status'],'prepared')
        self.assertTrue(state['reconciliation_required'])
        with self.assertRaises(PermissionError):self.activate()

    def test_explicit_reconciliation_preserves_unknown_and_verifies_both_trees(self):
        real=upgrade.exchange
        def interrupted(*args):real(*args);raise OSError('fixture interruption')
        with patch('bootstrap_upgrade.exchange',side_effect=interrupted):
            with self.assertRaises(OSError):self.activate()
        pin=upgrade.sha((self.base/'.bootstrap-upgrade.json').read_bytes())
        with self.assertRaises(PermissionError):
            upgrade.resolve(self.base,self.public,self.target,'0'*64,self.new)
        with self.assertRaises(PermissionError):
            upgrade.resolve(self.base,self.public,self.target,pin,self.old)
        result=upgrade.resolve(self.base,self.public,self.target,pin,self.new)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['prior_outcome'],'unknown')
        self.assertFalse(upgrade.reconcile(self.base)['reconciliation_required'])
        with self.assertRaises(PermissionError):
            upgrade.resolve(self.base,self.public,self.target,pin,self.new)

    def test_explicit_reconciliation_before_exchange_aborts_without_replay(self):
        with patch('bootstrap_upgrade.exchange',side_effect=OSError('fixture failure')):
            with self.assertRaises(OSError):self.activate()
        pin=upgrade.sha((self.base/'.bootstrap-upgrade.json').read_bytes())
        result=upgrade.resolve(self.base,self.public,self.target,pin,self.old)
        self.assertEqual(result['status'],'aborted')
        self.assertEqual(result['prior_outcome'],'unknown')
        with self.assertRaises(PermissionError):self.activate()

    def test_rollback_expiry_scope_independent_key_and_nonce(self):
        self.activate()
        for changes in ({'expires':149},{'expires':401},{'to':'d'*40},{'root':'/wrong'},
                        {'target':dict(self.target,instance_id='2')},{'from_manifest_sha256':'e'*64}):
            with self.subTest(changes=changes):
                with self.assertRaises(PermissionError):self.rollback(**changes)
        raw,sig=self.authorization()
        with self.assertRaises(PermissionError):
            upgrade.rollback(self.base,raw,sig,self.public,self.public,self.target,now=150)
        nonce=self.base/('.bootstrap-used-'+'c'*64);nonce.write_bytes(b'')
        with self.assertRaises(FileExistsError):self.rollback()
        self.assertEqual(upgrade.inventory(self.base/'bootstrap')[0],self.new)

    def test_installed_hardlink_symlink_and_untracked_code_fail_closed(self):
        root=self.base/'bootstrap';path=root/'fixture.py'
        os.link(path,self.base/'hardlink')
        with self.assertRaises(PermissionError):self.activate()
        (self.base/'hardlink').unlink();path.unlink();path.symlink_to('/etc/hostname')
        with self.assertRaises(OSError):self.activate()
        path.unlink();path.write_bytes(self.files(self.old)['fixture.py'])
        (root/'untracked.py').write_bytes(b'# must not execute\n')
        with self.assertRaises(PermissionError):self.activate()


if __name__=='__main__':unittest.main()
