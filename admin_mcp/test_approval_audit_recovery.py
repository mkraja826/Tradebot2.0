import tempfile
import unittest
from pathlib import Path
from approval_audit_chain import append

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"archive"
        self.key=b"k"*32
        append(self.path,self.key,{})
    def reject(self,data):
        self.path.write_bytes(data)
        with self.assertRaises(ValueError): append(self.path,self.key,{})
        self.assertEqual(self.path.read_bytes(),data)
    def test_partial(self):
        self.reject(self.path.read_bytes()+b'{"sequence":')
    def test_missing_newline(self):
        self.reject(self.path.read_bytes()[:-1])
    def test_noncanonical(self):
        self.reject(b" "+self.path.read_bytes())
