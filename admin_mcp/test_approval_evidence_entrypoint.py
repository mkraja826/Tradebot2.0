import unittest
from types import SimpleNamespace
from unittest.mock import patch
from approval_evidenced_executor import isolated_dry_run

class EntrypointTests(unittest.TestCase):
    @patch("pwd.getpwnam",side_effect=lambda name:SimpleNamespace(pw_uid={"recover-approval":1001,"recover-evidence":1002}[name]))
    @patch("os.geteuid",return_value=1001)
    @patch("approval_execution.claim")
    @patch("approval_execution.record_outcome")
    @patch("approval_evidence_ipc.submit",return_value="a"*64)
    def test_fixed_binding(self,submit,outcome,claim,uid,pwd):
        args=("a"*64,"b"*64,"c"*40)
        self.assertFalse(isolated_dry_run(None,{},"operator",*args)["executed"])
        submit.assert_called_once_with("/run/recover-evidence/evidence.sock",1002,*args)
    @patch("pwd.getpwnam",return_value=SimpleNamespace(pw_uid=1001))
    @patch("os.geteuid",return_value=1001)
    def test_shared_identity(self,uid,pwd):
        with self.assertRaises(PermissionError): isolated_dry_run(None,{},"operator","a"*64,"b"*64,"c"*40)
