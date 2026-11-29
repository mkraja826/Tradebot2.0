import sqlite3
import tempfile
import unittest
import shutil
from pathlib import Path
from provision_isolated_state import provision

class ProvisionTests(unittest.TestCase):
    def test_fresh_state(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path("/tmp/recover-state-"+Path(d).name)
            self.addCleanup(shutil.rmtree,root,True)
            provision(root)
            with sqlite3.connect(root/"approvals.sqlite") as db:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(),("ok",))
                self.assertEqual(db.execute("SELECT count(*) FROM execution_claims").fetchone(),(0,))
            self.assertEqual((root/"approvals.sqlite").stat().st_mode & 0o777,0o600)
            with self.assertRaises(FileExistsError): provision(root)
            with self.assertRaises(ValueError): provision("/opt/recover-trading")
