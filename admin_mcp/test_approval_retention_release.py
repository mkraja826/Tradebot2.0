import unittest
import tempfile
import hashlib
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

class ReleaseTests(unittest.TestCase):
    def test_release_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"service.py"
            p.write_bytes(b"candidate")
            manifest={p.name:hashlib.sha256(b"candidate").hexdigest()}
            self.assertTrue(verify_release(d,manifest))
            p.write_bytes(b"modified")
            with self.assertRaises(ValueError): verify_release(d,manifest)
    def test_rollback_preserves_state(self):
        self.assertTrue(rollback_plan("a"*40,"b"*40,schema_compatible=True)["preserve_retention_database"])
        with self.assertRaises(ValueError): rollback_plan("a"*40,"b"*40,schema_compatible=False)
