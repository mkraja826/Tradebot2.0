import tempfile
import unittest
from pathlib import Path
import approval_audit_chain as chain

class AuditChainTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"audit.jsonl"
        self.key=b"k"*32
    def test_append(self):
        chain.append(self.path,self.key,{"event":"claimed"})
        result=chain.append(self.path,self.key,{"event":"dry_run_completed"})
        with self.path.open("rb") as f:
            self.assertEqual(chain.verify(f,self.key),result)
    def test_tamper(self):
        chain.append(self.path,self.key,{"event":"claimed"})
        self.path.write_bytes(self.path.read_bytes().replace(b"claimed",b"changed"))
        with self.assertRaises(ValueError):
            chain.append(self.path,self.key,{})
    def test_wrong_key(self):
        chain.append(self.path,self.key,{})
        with self.assertRaises(ValueError):
            chain.append(self.path,b"x"*32,{})
    def test_short_key(self):
        with self.assertRaises(ValueError):
            chain.append(self.path,b"x",{})
    def test_symlink(self):
        target=self.path.with_suffix(".target")
        target.touch()
        self.path.symlink_to(target)
        with self.assertRaises(OSError):
            chain.append(self.path,self.key,{})
