import unittest
from shell_jobs import dispatch_argv, unit


class ShellDispatchTests(unittest.TestCase):
    def test_fixed_systemd_entrypoint_and_limits(self):
        argv=dispatch_argv('a'*32,300)
        self.assertIn('--property=RuntimeMaxSec=300',argv)
        self.assertIn('--property=KillMode=control-group',argv)
        self.assertIn('--property=StandardOutput=null',argv)
        self.assertIn('--property=StandardError=null',argv)
        self.assertEqual(argv[-5:],['-I','-B','/opt/recover-admin-v2/bootstrap/shell_job_runner.py','run','a'*32])
        self.assertEqual(sum(x=='--' for x in argv),1)

    def test_caller_cannot_inject_systemd_arguments(self):
        for value in ('a'*32+';id','../unit','--user','A'*32):
            with self.assertRaises(ValueError):unit(value)
        for timeout in (0,604801,'300;id',True):
            with self.assertRaises(ValueError):dispatch_argv('a'*32,timeout)


if __name__=='__main__':unittest.main()
