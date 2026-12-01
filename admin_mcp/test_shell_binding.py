from copy import deepcopy
from types import SimpleNamespace
import stat
import unittest
from shell_binding import prepare, digest


class ShellBindingTests(unittest.TestCase):
    def setUp(self):
        self.target=dict(project='test-project',zone='test-zone',instance='test-vm',instance_id='123')
        self.policy=dict(version=1,enabled=True,root_enabled=True,target=self.target,user='recover-shell',
                         maximum_timeout_seconds=300,maximum_output_bytes=65536)
        self.user=SimpleNamespace(pw_name='recover-shell',pw_uid=999,pw_gid=999)
        self.directory=SimpleNamespace(st_mode=stat.S_IFDIR|0o755,st_dev=1,st_ino=42)
        self.args=dict(script='id\nprintf hello\n',cwd='/tmp',identity='user',timeout_seconds='300',output_limit_bytes='65536')

    def build(self,**changes):
        values=dict(arguments=self.args,policy=self.policy,observed_target=self.target,user_record=self.user,
                    supplementary_groups=[999],cwd_info=self.directory)
        values.update(changes)
        return prepare(**values)

    def test_all_authorized_dimensions_change_digest(self):
        baseline=digest(self.build())
        for key,value in (('script','id -u\n'),('cwd','/var/tmp'),('identity','root'),('timeout_seconds','299'),('output_limit_bytes','100')):
            with self.subTest(key=key):
                self.assertNotEqual(baseline,digest(self.build(arguments=dict(self.args,**{key:value}))))
        other=SimpleNamespace(st_mode=stat.S_IFDIR|0o755,st_dev=1,st_ino=43)
        self.assertNotEqual(baseline,digest(self.build(cwd_info=other)))

    def test_wrong_vm_and_broker_group_rejected(self):
        with self.assertRaises(PermissionError): self.build(observed_target=dict(self.target,instance_id='456'))
        with self.assertRaises(PermissionError): self.build(supplementary_groups=[999,1001])
        with self.assertRaises(PermissionError): self.build(user_record=SimpleNamespace(pw_name='recover-shell',pw_uid=0,pw_gid=0))

    def test_root_disabled_and_policy_limits(self):
        with self.assertRaises(PermissionError):
            self.build(arguments=dict(self.args,identity='root'),policy=dict(self.policy,root_enabled=False))
        with self.assertRaises(PermissionError): self.build(arguments=dict(self.args,timeout_seconds='301'))
        with self.assertRaises(PermissionError): self.build(policy=dict(self.policy,enabled=False))

    def test_no_inherited_environment_or_mutation(self):
        before=deepcopy(self.args)
        result=self.build()
        self.assertEqual(self.args,before)
        self.assertEqual(set(result['environment']),{'PATH','LANG','HOME'})
        self.assertEqual(result['identity'],dict(uid=999,gid=999,groups=[999]))


if __name__=='__main__': unittest.main()
