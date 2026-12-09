"""Offline shell cwd identity checks, no actual shell execution."""
import io
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import shell_runtime as runtime


class HostCwdTests(unittest.TestCase):
    def test_mountinfo_detects_same_device_readonly_bind(self):
        alias='/run/recover-admin-host-cwd/tmp'
        line='41 30 8:1 /tmp '+alias+' ro,nosuid - ext4 /dev/fixture rw\n'
        with patch('builtins.open',return_value=io.StringIO(line)):
            self.assertTrue(runtime._readonly_mount(alias))

    def test_writable_and_stacked_mounts_rejected(self):
        alias='/run/recover-admin-host-cwd/tmp'
        for options in ('rw,nosuid','ro,rw'):
            with patch('builtins.open',return_value=io.StringIO(
                    '41 30 8:1 /tmp '+alias+' '+options+' - ext4 /dev/fixture rw\n')):
                self.assertFalse(runtime._readonly_mount(alias))
        line='41 30 8:1 /tmp '+alias+' ro - ext4 /dev/fixture rw\n'
        with patch('builtins.open',return_value=io.StringIO(line+line)):
            self.assertFalse(runtime._readonly_mount(alias))

    def test_alias_scope_and_missing_mount(self):
        with patch.object(runtime,'_readonly_mount',return_value=True) as checked:
            self.assertEqual(runtime._worker_cwd('/tmp/example'),'/run/recover-admin-host-cwd/tmp/example')
            self.assertEqual(runtime._worker_cwd('/var/tmp'),'/run/recover-admin-host-cwd/var-tmp')
            self.assertEqual(runtime._worker_cwd('/tmp-other'),'/tmp-other')
            self.assertEqual(checked.call_count,2)
        with patch.object(runtime,'_readonly_mount',return_value=False):
            with self.assertRaises(PermissionError):
                runtime._worker_cwd('/tmp')

    def test_original_argument_and_inode_binding_preserved(self):
        args=dict(script=':',cwd='/tmp/example',identity='user',timeout_seconds='1',output_limit_bytes='1')
        user=SimpleNamespace(pw_name='recover-shell',pw_uid=123,pw_gid=123)
        metadata=SimpleNamespace(st_dev=8,st_ino=42)
        with patch.object(runtime,'configuration',return_value=({'user':'recover-shell'},{})), \
             patch('pwd.getpwnam',return_value=user), patch.object(runtime.os,'getgrouplist',return_value=[123]), \
             patch.object(runtime,'_readonly_mount',return_value=True), patch.object(runtime,'open_cwd',return_value=9) as opened, \
             patch.object(runtime.os,'fstatvfs',return_value=SimpleNamespace(f_flag=os.ST_RDONLY)), \
             patch.object(runtime.os,'fstat',return_value=metadata), patch.object(runtime.os,'close'), \
             patch.object(runtime,'prepare',return_value={'sealed':True}) as prepare:
            runtime.binding(args,host_worker=True)
            opened.assert_called_with('/run/recover-admin-host-cwd/tmp/example')
            prepare.assert_called_with(args,{'user':'recover-shell'},{},user,[123],metadata)
            runtime.binding(args)
            opened.assert_called_with('/tmp/example')

    def test_writable_opened_alias_fails_before_preparation(self):
        args=dict(script=':',cwd='/tmp',identity='user',timeout_seconds='1',output_limit_bytes='1')
        user=SimpleNamespace(pw_name='recover-shell',pw_uid=123,pw_gid=123)
        with patch.object(runtime,'configuration',return_value=({'user':'recover-shell'},{})), \
             patch('pwd.getpwnam',return_value=user), patch.object(runtime.os,'getgrouplist',return_value=[123]), \
             patch.object(runtime,'_readonly_mount',return_value=True), patch.object(runtime,'open_cwd',return_value=9), \
             patch.object(runtime.os,'fstatvfs',return_value=SimpleNamespace(f_flag=0)), \
             patch.object(runtime.os,'close') as closed, patch.object(runtime,'prepare') as prepare:
            with self.assertRaises(PermissionError):
                runtime.binding(args,host_worker=True)
            prepare.assert_not_called()
            closed.assert_called_once_with(9)

    def test_invalid_canonical_path_rejected_before_open(self):
        args=dict(script=':',cwd='/tmp/../etc',identity='user',timeout_seconds='1',output_limit_bytes='1')
        with patch.object(runtime,'open_cwd') as opened:
            with self.assertRaises(ValueError):
                runtime.binding(args,host_worker=True)
            opened.assert_not_called()


if __name__=='__main__':
    unittest.main()
