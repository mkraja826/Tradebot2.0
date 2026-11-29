import hashlib
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from build_release_package import build

class PackageTests(unittest.TestCase):
    def test_package(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"candidate.tar.gz"
            expected=build(path)
            with tarfile.open(path) as archive:
                prefix="recover-release-admin/"
                manifest=json.load(archive.extractfile(prefix+"PACKAGE-SHA256.json"))
                self.assertEqual(expected,manifest)
                for name,digest in manifest.items():
                    self.assertEqual(hashlib.sha256(archive.extractfile(prefix+name).read()).hexdigest(),digest)
                for name in ("approval_release_manager.py","approval_release_worker.py","approval_release_startup.py","approval_rollback_ipc.py","recover-release-isolated.service","approval-requirements.lock"):
                    self.assertIn(name,manifest)
                self.assertTrue(all(m.isfile() for m in archive.getmembers()))
            with self.assertRaises(FileExistsError): build(path)
