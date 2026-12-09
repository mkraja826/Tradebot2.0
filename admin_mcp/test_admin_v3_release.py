"""Regression fixtures for unsigned preview and exact committed-source preflight."""
import hashlib
import json
import unittest
import zipfile
from unittest.mock import patch
from admin_mcp import tb2_admin as admin


class AdminV3ReleaseTests(unittest.TestCase):
    revision = "a" * 40

    def test_missing_source_does_not_authorize(self):
        with patch.object(admin, "source_revision", return_value={"status": "source_verification_failed"}):
            report = admin.release_preflight(self.revision)
        self.assertEqual(report["status"], "source_unavailable")
        self.assertFalse(report["deployment_authorized"])

    def test_commit_and_regular_blob_inventory(self):
        files = {"admin_mcp/" + x for x in admin._CONNECTOR_PACKAGE_FILES}
        listing = "\n".join("100644 blob " + "b"*40 + "\t" + x for x in sorted(files))
        with patch.object(admin, "source_revision", return_value={"status": "verified", "commit": "c"*40}), \
             patch.object(admin, "command", side_effect=[
                 {"exit_code": 0, "stdout": self.revision+"\n"},
                 {"exit_code": 0, "stdout": listing}]):
            report = admin.release_preflight(self.revision)
        self.assertEqual(report["status"], "candidate_inputs_observed")
        self.assertFalse(report["signature_verified"])
        self.assertFalse(report["batch_tests_verified"])
        self.assertFalse(report["deployment_authorized"])

    def test_invalid_commit_rejected(self):
        with self.assertRaises(ValueError):
            admin.release_preflight("HEAD")

    def test_preview_fails_closed_without_inputs(self):
        with patch.object(admin, "release_preflight", return_value={"status": "candidate_inputs_incomplete"}):
            report = admin.release_candidate_build(self.revision, 1)
        self.assertFalse(report["deployable"])
        self.assertEqual(report["status"], "candidate_inputs_unavailable")

    def test_disposable_preview_hashes_and_cleanup(self):
        seen = []
        def fixture_build(repo, revision, sequence, dest):
            seen.append(dest)
            dest.mkdir()
            archive = dest/"connector.pyz"
            with zipfile.ZipFile(archive, "x") as z:
                for filename in admin._CONNECTOR_PACKAGE_FILES:
                    z.writestr("__main__.py" if filename == "vm_connector.py" else filename, "pass\n")
            (dest/"manifest.json").write_text(json.dumps({
                "commit": revision, "sequence": sequence,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}))
        with patch.object(admin, "release_preflight", return_value={"status": "candidate_inputs_observed"}), \
             patch("build_vm_connector.build", side_effect=fixture_build):
            report = admin.release_candidate_build(self.revision, 3)
        self.assertEqual(report["status"], "unsigned_connector_preview_verified")
        self.assertTrue(report["syntax_checked"])
        self.assertFalse(report["signed"])
        self.assertFalse(report["artifact_retained"])
        self.assertFalse(report["deployable"])
        self.assertFalse(seen[0].exists())


if __name__ == "__main__":
    unittest.main()
