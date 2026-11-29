import os
import unittest
from unittest.mock import patch
from approval_permission_probe import verify_access

class ProbeTests(unittest.TestCase):
    @patch("os.geteuid",return_value=1001)
    @patch("os.access",return_value=False)
    def test_denied(self,access,uid):
        verify_access(1001,[("/private",os.W_OK,False)])
        access.assert_called_once_with("/private",os.W_OK,effective_ids=True)
    @patch("os.geteuid",return_value=1001)
    @patch("os.access",return_value=True)
    def test_excess_access(self,access,uid):
        with self.assertRaises(PermissionError): verify_access(1001,[("/private",os.W_OK,False)])
    @patch("os.geteuid",return_value=0)
    def test_root(self,uid):
        with self.assertRaises(PermissionError): verify_access(0,[])
