import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import shell_runtime

class HostCwdBindingTests(unittest.TestCase):
    def bind(self,cwd,mounted):
        with patch.object(shell_runtime,'configuration',return_value=({'user':'recover-shell'},{})), \
             patch('pwd.getpwnam') as user,patch('os.getgrouplist',return_value=[]), \
             patch.object(shell_runtime.os.path,'ismount',return_value=mounted), \
             patch.object(shell_runtime,'open_cwd',return_value=9) as opened, \
             patch.object(shell_runtime.os,'fstat'),patch.object(shell_runtime.os,'close'), \
             patch.object(shell_runtime,'prepare'):
            shell_runtime.binding({'cwd':cwd})
            return opened.call_args.args[0]
    def test_only_mounted_fixed_host_directories_are_used(self):
        self.assertEqual(self.bind('/tmp',True),'/run/recover-admin-host-cwd/tmp')
        self.assertEqual(self.bind('/var/tmp/work',True),'/run/recover-admin-host-cwd/var-tmp/work')
        self.assertEqual(self.bind('/tmp/work',False),'/tmp/work')
        self.assertEqual(self.bind('/tmp-other',True),'/tmp-other')
        self.assertEqual(self.bind('/',True),'/')

if __name__=='__main__':unittest.main()
