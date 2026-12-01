"""Exact root bootstrap bytes must come from Git, not mutable working files."""
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from build_release_package import build


class CommittedBootstrapTests(unittest.TestCase):
    def test_dirty_checkout_and_untracked_code_cannot_change_exact_package(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);repo=root/'repo';repo.mkdir();admin=repo/'admin_mcp';admin.mkdir()
            subprocess.run(['git','init','-q',str(repo)],check=True)
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL)
            files={'vm_control.py':b'approved = True\n','vm_connector.py':b'connector = True\n',
                   'approval_page.js':b'// approved\n','approval-requirements.lock':b'# reviewed\n',
                   'systemd/example.socket':b'[Socket]\n','test_fixture.py':b'# must not ship\n'}
            for name,data in files.items():
                path=admin/name;path.parent.mkdir(exist_ok=True);path.write_bytes(data)
            git('-c','core.autocrlf=false','add','.')
            git('-c','user.name=Fixture','-c','user.email=fixture@invalid.example','commit','-qm','approved')
            commit=git('rev-parse','HEAD').decode().strip()
            (admin/'vm_control.py').write_bytes(b'unreviewed = True\r\n')
            (admin/'untracked.py').write_bytes(b'must_not_ship = True\n')
            output=root/'bootstrap.tar.gz';manifest=build(output,repo=repo,revision=commit)
            with tarfile.open(output) as package:
                names=set(package.getnames())
                self.assertNotIn('recover-release-admin/untracked.py',names)
                self.assertNotIn('recover-release-admin/test_fixture.py',names)
                self.assertIn('recover-release-admin/systemd/example.socket',names)
                self.assertFalse(any('\\' in name for name in names))
                for name,data in files.items():
                    if name.startswith('test_'):continue
                    self.assertEqual(package.extractfile('recover-release-admin/'+name).read(),data)
                    self.assertEqual(manifest[name],hashlib.sha256(data).hexdigest())
                provenance=json.load(package.extractfile('recover-release-admin/BUILD-REVISION.json'))
                self.assertEqual(provenance,dict(commit=commit,source='committed_git_objects'))


if __name__=='__main__':unittest.main()
