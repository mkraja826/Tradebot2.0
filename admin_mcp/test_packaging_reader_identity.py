"""Real Git ownership guard regression; no service, credential or signer access."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import consolidated_package as package
from build_vm_connector import git_read

class ReaderIdentityTests(unittest.TestCase):
    def test_complete_build_reads_only_explicit_cross_owner_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);repo=root/'source';repo.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args])
            git('init','-q')
            names=set(package.REQUIRED_BOOTSTRAP)|{'vm_connector.py','approval_page.js'}
            for name in package.CONNECTOR_MEMBERS:names.add('vm_connector.py' if name=='__main__.py' else name)
            names.discard('BUILD-REVISION.json')
            for name in names:
                path=repo/'admin_mcp'/name;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(b'fixture\n')
            git('add','.')
            git('-c','user.name=Fixture','-c','user.email=fixture@invalid.example','commit','-qm','fixture')
            revision=git('rev-parse','HEAD').decode().strip()
            config=(repo/'.git/config').read_bytes()
            env={'GIT_TEST_ASSUME_DIFFERENT_OWNER':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_CONFIG_NOSYSTEM':'1'}
            with patch.dict(os.environ,env):
                refused=subprocess.run(['git','-C',str(repo),'rev-parse','HEAD'],capture_output=True)
                self.assertNotEqual(refused.returncode,0)
                self.assertIn(b'dubious ownership',refused.stderr)
                report=package.build(repo,revision,7,root/'first')
                package.build(repo,revision,7,root/'second')
                self.assertFalse(report['signature_verified'])
                self.assertEqual({p.name:p.read_bytes() for p in (root/'first').iterdir()},
                                 {p.name:p.read_bytes() for p in (root/'second').iterdir()})
                with self.assertRaises(subprocess.CalledProcessError):
                    subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],stderr=subprocess.DEVNULL)
            self.assertEqual((repo/'.git/config').read_bytes(),config)

    def test_trust_is_exact_repository_and_command_local(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory)
            with patch('build_vm_connector.subprocess.check_output',return_value=b'ok') as call:
                self.assertEqual(git_read(repo,'show','a'*40+':admin_mcp/file.py'),b'ok')
            argv=call.call_args.args[0]
            self.assertEqual(argv[:5],['git','-c','safe.directory='+str(repo.resolve()),'-C',str(repo.resolve())])
            self.assertNotIn('--global',argv);self.assertNotIn('safe.directory=*',argv)
