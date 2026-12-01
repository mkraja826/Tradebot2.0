from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from shell_jobs import Jobs


class ShellRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.jobs=Jobs('owner',Path(self.temp.name),run=Mock(return_value=b'LoadState=loaded\nActiveState=active\n'))
        self.jobs.ledger.initialize()
        self.jobs.protected=lambda:self.jobs
        self.jobs.binding=lambda _:dict(boot_id='old-boot')
        self.jobs.ledger.claim('a'*32,'b'*64,'c'*64,'owner','d'*64,'root','e'*64)
        self.addCleanup(patch.stopall)
        patch('shell_jobs.boot_identity',return_value='old-boot').start()

    def test_running_unit_disappears_without_reexecution(self):
        self.jobs.ledger.start('a'*32,'owner','d'*64)
        self.jobs.run.return_value=b'LoadState=not-found\nActiveState=inactive\n'
        row=self.jobs.status('a'*32)
        self.assertEqual(row['status'],'interrupted')
        self.assertFalse(row['completion_verified'])
        self.assertEqual(self.jobs.run.call_args.args[0][1],'show')

    def test_failed_observation_does_not_invent_terminal_state(self):
        self.jobs.ledger.start('a'*32,'owner','d'*64)
        self.jobs.run.side_effect=RuntimeError('observation unavailable')
        self.assertEqual(self.jobs.status('a'*32)['status'],'running')

    def test_reboot_preserves_unknown_dispatch_and_never_retries(self):
        with patch('shell_jobs.boot_identity',return_value='new-boot'):
            row=self.jobs.status('a'*32)
        self.assertEqual(row['status'],'unknown')
        self.assertEqual(row['reason'],'host_rebooted')
        self.jobs.run.assert_not_called()
        with self.assertRaises(PermissionError):self.jobs.ledger.start('a'*32,'owner','d'*64)


if __name__=='__main__':unittest.main()
