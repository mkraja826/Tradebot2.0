"""Offline review adapter regressions. No VM key, installed package or service access."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from build_release_package import archive
import vm_release
import consolidated_package


class ConsolidatedReviewTests(unittest.TestCase):
    source = "a" * 40
    target = "b" * 40
    sequence = 12

    def review(self, **changes):
        args = dict(commit=self.target, sequence=self.sequence, from_commit=self.source)
        args.update(changes)
        return vm_release.review_consolidated_candidate(**args)

    def test_reproducible_archive_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            left, right = Path(d) / "one.tar.gz", Path(d) / "two.tar.gz"
            files = {"a.py": b"pass\n", "b.py": b"hello\n"}
            archive(left, files)
            archive(right, dict(reversed(list(files.items()))))
            self.assertEqual(left.read_bytes(), right.read_bytes())

    def test_valid_review_remains_nonactivating(self):
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "release.pub"
            key.write_bytes(b"fixture-public-key")
            fixture = dict(manifest_sha256="c"*64, signature_verified=True,
                           integrity_verified=True, commit=self.target, sequence=self.sequence)
            with patch.object(vm_release, "active", return_value=self.source), \
                 patch.object(vm_release, "verify", return_value=(Path("/unused"), 11)), \
                 patch.object(vm_release, "trusted", return_value=key) as protected, \
                 patch.object(consolidated_package, "verify_signature", return_value=fixture) as checked:
                report = self.review()
            self.assertTrue(report["previous_signature_verified"])
            self.assertTrue(report["signature_verified"])
            self.assertFalse(report["activation_supported"])
            self.assertFalse(report["deployment_authorized"])
            self.assertEqual(checked.call_count, 2)
            self.assertEqual(protected.call_count, 11)

    def test_wrong_active_source_rejected(self):
        with patch.object(vm_release, "active", return_value="c"*40), \
             patch.object(vm_release, "verify") as verified:
            with self.assertRaises(PermissionError):
                self.review()
            verified.assert_not_called()

    def test_sequence_must_advance(self):
        with patch.object(vm_release, "active", return_value=self.source), \
             patch.object(vm_release, "verify", return_value=(Path("/unused"), 12)), \
             patch.object(vm_release, "trusted") as protected:
            with self.assertRaises(PermissionError):
                self.review()
            protected.assert_not_called()

    def test_unprotected_artifact_rejected_before_signature_review(self):
        with patch.object(vm_release, "active", return_value=self.source), \
             patch.object(vm_release, "verify", return_value=(Path("/unused"), 11)), \
             patch.object(vm_release, "trusted", side_effect=PermissionError), \
             patch.object(consolidated_package, "verify_signature") as checked:
            with self.assertRaises(PermissionError):
                self.review()
            checked.assert_not_called()

    def test_changed_source_detected(self):
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "release.pub"
            key.write_bytes(b"fixture-public-key")
            with patch.object(vm_release, "active", side_effect=[self.source, "c"*40]), \
                 patch.object(vm_release, "verify", return_value=(Path("/unused"), 11)), \
                 patch.object(vm_release, "trusted", return_value=key), \
                 patch.object(consolidated_package, "verify_signature", return_value={"manifest_sha256": "d"*64}):
                with self.assertRaises(PermissionError):
                    self.review()

    def test_changed_candidate_detected(self):
        with tempfile.TemporaryDirectory() as d:
            key = Path(d) / "release.pub"
            key.write_bytes(b"fixture-public-key")
            with patch.object(vm_release, "active", return_value=self.source), \
                 patch.object(vm_release, "verify", return_value=(Path("/unused"), 11)), \
                 patch.object(vm_release, "trusted", return_value=key), \
                 patch.object(consolidated_package, "verify_signature", side_effect=[
                     {"manifest_sha256": "d"*64}, {"manifest_sha256": "e"*64}]):
                with self.assertRaises(PermissionError):
                    self.review()


if __name__ == "__main__":
    unittest.main()
