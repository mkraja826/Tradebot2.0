import os
import tempfile
import unittest
from pathlib import Path
from approval_install_preflight import check_path,check_identities,check_candidate

class PreflightTests(unittest.TestCase):
    def test_distinct(self):
        check_identities(1001,1002,1003)
    def test_root(self):
        with self.assertRaises(ValueError): check_identities(0,1002,1003)
    def test_shared(self):
        with self.assertRaises(ValueError): check_identities(1001,1001,1003)
    def test_commit(self):
        check_candidate("a"*40,"a"*40)
        with self.assertRaises(ValueError): check_candidate("a"*40,"b"*40)
    def test_permissions_and_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"key"
            p.write_bytes(b"test")
            p.chmod(0o600)
            check_path(p,os.getuid(),os.getgid(),0o600)
            p.chmod(0o644)
            with self.assertRaises(ValueError): check_path(p,os.getuid(),os.getgid(),0o600)
            q=Path(d)/"link"
            q.symlink_to(p)
            with self.assertRaises(ValueError): check_path(q,os.getuid(),os.getgid(),0o777)
