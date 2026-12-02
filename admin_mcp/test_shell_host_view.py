"""Actual per-connection mount namespaces; no production policy or credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

from shell_binding import open_cwd, verify_cwd


@unittest.skipUnless(sys.platform == 'linux', 'Linux directory descriptors required')
class RootDescriptorTests(unittest.TestCase):
    def test_host_view_fails_closed_for_missing_writable_or_wrong_root(self):
        import shell_runtime
        with patch('shell_runtime.open_cwd',side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):shell_runtime.host_root()
        with tempfile.TemporaryDirectory() as directory:
            # A plain directory must never silently substitute for the mount.
            opened=[]
            def fixture_open(path):
                self.assertEqual(path,'/run/recover-admin-host-root')
                fd=open_cwd(directory);opened.append(fd);return fd
            info=os.stat(directory)
            with patch('shell_runtime.open_cwd',side_effect=fixture_open):
                with self.assertRaises(PermissionError):shell_runtime.host_root()
                with patch('shell_runtime.os.stat',return_value=info), \
                     patch('shell_runtime.os.fstatvfs',return_value=SimpleNamespace(f_flag=0)):
                    with self.assertRaises(PermissionError):shell_runtime.host_root()
            for fd in opened:
                with self.assertRaises(OSError):os.fstat(fd)

    def test_pinned_root_walk_preserves_symlink_and_replacement_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'tmp').mkdir()
            (root/'link').symlink_to(root/'tmp', target_is_directory=True)
            rootfd = open_cwd(directory)
            try:
                fd = open_cwd('/tmp', root_fd=rootfd)
                try:
                    info = os.fstat(fd)
                    binding = dict(cwd=dict(device=info.st_dev,inode=info.st_ino))
                    verify_cwd(binding, fd)
                    (root/'tmp').rename(root/'old')
                    (root/'tmp').mkdir()
                    other = open_cwd('/tmp', root_fd=rootfd)
                    try:
                        with self.assertRaises(PermissionError):verify_cwd(binding, other)
                    finally:os.close(other)
                    with self.assertRaises(OSError):open_cwd('/link', root_fd=rootfd)
                finally:os.close(fd)
            finally:os.close(rootfd)


ENABLED = (sys.platform == 'linux' and os.geteuid() == 0 and
           os.environ.get('RECOVER_SHELL_SYSTEMD_TESTS') == '1')


@unittest.skipUnless(ENABLED, 'opt-in disposable root systemd host required')
class HostNamespaceTests(unittest.TestCase):
    def test_independent_private_tmp_plans_match_real_runner_cwd(self):
        fixture = tempfile.TemporaryDirectory(prefix='recover-host-view-',dir='/var/lib')
        self.addCleanup(fixture.cleanup)
        # ProtectHome deliberately hides the GitHub checkout under /home.
        # Copy fixture modules to a protected path, just like installation.
        source = fixture.name
        for module in Path(__file__).resolve().parent.glob('*.py'):
            shutil.copyfile(module,Path(source)/module.name)
        # Only identity/policy fixtures are supplied. The real binding, inode
        # walking, protected-view validation and systemd namespaces are used.
        script = f'''import sys,os,json,pwd
from types import SimpleNamespace
sys.path.insert(0,{source!r})
import shell_runtime as runtime
from shell_binding import digest
target=dict(project='fixture',zone='fixture',instance='fixture',instance_id='1')
policy=dict(version=1,enabled=True,root_enabled=True,target=target,user='recover-shell',maximum_timeout_seconds=60,maximum_output_bytes=4096)
runtime.configuration=lambda:(policy,target)
pwd.getpwnam=lambda name:SimpleNamespace(pw_name='recover-shell',pw_uid=65534,pw_gid=65534)
os.getgrouplist=lambda name,gid:[65534]
result={{}}
for identity in ('user','root'):
 args=dict(script='id',cwd='/tmp',identity=identity,timeout_seconds='10',output_limit_bytes='1024')
 result[identity]=runtime.binding(args,host_view=True)
result['private_tmp_inode']=os.stat('/tmp').st_ino
print(json.dumps(result))
'''
        results = []
        for _ in range(2):
            name = 'recover-test-host-view-' + uuid.uuid4().hex
            command = ['systemd-run','--quiet','--wait','--pipe','--collect','--unit='+name]
            for value in ('User=root','Group=root','PrivateTmp=yes','PrivateNetwork=yes',
                          'ProtectHome=yes','NoNewPrivileges=yes','ProtectKernelTunables=yes',
                          'ProtectKernelModules=yes','ProtectControlGroups=yes','RestrictSUIDSGID=yes',
                          'RestrictAddressFamilies=AF_UNIX',
                          'CapabilityBoundingSet=CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER',
                          'BindReadOnlyPaths=/proc/1/root:/run/recover-admin-host-root',
                          'RuntimeMaxSec=20','MemoryMax=128M','TasksMax=8'):
                command += ['--property='+value]
            output = subprocess.run(command+[sys.executable,'-I','-B','-c',script],
                                    capture_output=True,text=True,timeout=30)
            self.assertEqual(output.returncode,0,output.stderr)
            results.append(json.loads(output.stdout))
        actual = os.stat('/tmp')
        expected = dict(device=actual.st_dev,inode=actual.st_ino)
        for identity in ('user','root'):
            self.assertEqual(results[0][identity],results[1][identity])
            self.assertEqual(results[0][identity]['cwd'],expected)
        for result in results:
            self.assertNotEqual(result['private_tmp_inode'],actual.st_ino)


if __name__ == '__main__':unittest.main()
