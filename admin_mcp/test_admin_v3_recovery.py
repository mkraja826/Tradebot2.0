"""Offline recovery inventory tests; no exchange credentials or live journal."""
import hashlib
import json
import unittest
from unittest.mock import patch, mock_open
from types import SimpleNamespace
import stat
from admin_mcp import tb2_admin as admin


def packet(roles=admin._GOLD_REVIEW_ROLES):
    digests = {r: hashlib.sha256(r.encode()).hexdigest() for r in roles}
    missing = [r for r in admin._GOLD_REVIEW_ROLES if r not in digests]
    return {"schema_version": 1, "review_status": "incomplete" if missing else "unverified",
            "missing_roles": missing, "duplicate_artifacts": False,
            "artifact_sha256": digests, "attribution_verified": False, "execution_effect": "none"}


class AdminV3RecoveryTests(unittest.TestCase):
    def inventory(self, value):
        with patch.object(admin.os, "open", side_effect=[10, 11]), \
             patch.object(admin.os, "close"), \
             patch.object(admin.os, "fstat", side_effect=[
                 SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755),
                 SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o644, st_nlink=1)]), \
             patch.object(admin.os, "fdopen", mock_open(read_data=json.dumps(value).encode())):
            return admin._gold_review_inventory()

    def test_complete_packet_does_not_establish_ownership(self):
        result = self.inventory(packet())
        self.assertEqual(result["status"], "packet_present_unverified")
        self.assertFalse(result["attribution_verified"])
        self.assertFalse(result["provenance_verified"])
        self.assertNotIn("artifact_sha256", result)

    def test_missing_roles(self):
        result = self.inventory(packet(("entry_receipt",)))
        self.assertEqual(result["status"], "packet_incomplete")
        self.assertIn("closing_receipts", result["missing_roles"])

    def test_reject_false_verification(self):
        p = packet()
        p["attribution_verified"] = True
        self.assertEqual(self.inventory(p)["status"], "packet_invalid")

    def test_inconsistent_duplicate_flag_rejected(self):
        p = packet()
        p["artifact_sha256"]["closing_receipts"] = p["artifact_sha256"]["entry_receipt"]
        self.assertEqual(self.inventory(p)["status"], "packet_invalid")

    def test_missing_file_is_unavailable(self):
        with patch.object(admin.os, "open", side_effect=FileNotFoundError):
            self.assertEqual(admin._gold_review_inventory()["status"], "packet_unavailable")

    def test_untrusted_directory_is_rejected(self):
        with patch.object(admin.os, "open", return_value=10) as opened, \
             patch.object(admin.os, "close"), \
             patch.object(admin.os, "fstat", return_value=SimpleNamespace(st_uid=1000, st_mode=0o777)):
            self.assertEqual(admin._gold_review_inventory()["status"], "packet_invalid")
        self.assertEqual(opened.call_count, 1)

    def test_preview_and_status_never_authorize(self):
        with patch.object(admin, "_gold_review_inventory", return_value={
            "status": "packet_present_unverified", "missing_roles": [],
            "present_roles": list(admin._GOLD_REVIEW_ROLES), "duplicate_artifacts": False}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={
                 "runtime_fresh": True, "reported_blocker": "unattributed_fill"}):
            preview = admin.gold_recovery_preview()
            status = admin.gold_recovery_status()
            comparison = admin.gold_journal_consistency()
        self.assertFalse(preview["recovery_authorized"])
        self.assertFalse(status["recovery_verified"])
        self.assertFalse(comparison["comparison_performed"])
        self.assertEqual(preview["reported_blocker"], "unattributed_fill")

    def test_registration(self):
        self.assertTrue({"gold_broker_evidence", "gold_journal_consistency",
            "gold_recovery_preview", "gold_recovery_status"}.issubset(admin.admin_capabilities()["tools"]))


if __name__ == "__main__":
    unittest.main()
