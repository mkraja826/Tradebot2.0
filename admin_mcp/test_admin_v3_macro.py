"""Macro source identity diagnostics, without importing the live engine."""
import unittest
from unittest.mock import patch
from admin_mcp import tb2_admin as admin


class AdminV3MacroTests(unittest.TestCase):
    def test_source_comparison_distinguishes_disk_from_runtime(self):
        directory = "/opt/recover-gold/releases/gold-v21-management-window-05"
        listing = "\n".join(
            "100644 blob " + "a"*40 + "\t" + "recover_trading/" + f
            for f in admin._GOLD_MACRO_SOURCE_FILES)
        with patch.object(admin, "active_release_inventory", return_value={
            "services": [{"unit": admin._GOLD_RELEASE_UNITS[0], "release_directory": directory}]}), \
             patch.object(admin, "command", return_value={"exit_code": 0, "stdout": listing}), \
             patch.object(admin, "_gold_source_blob", side_effect=["a"*40, "b"*40, None]):
            result = admin.gold_macro_status()
        self.assertEqual(result["status"], "source_comparison_partial")
        self.assertEqual([x["comparison"] for x in result["files"]], ["match", "different", "unavailable"])
        self.assertFalse(result["active_macro_policy_verified"])
        self.assertEqual(result["provider_health"], "unverified")
        self.assertEqual(result["execution_effect"], "none")

    def test_unexpected_directory_not_read(self):
        with patch.object(admin, "active_release_inventory", return_value={
            "services": [{"unit": admin._GOLD_RELEASE_UNITS[0], "release_directory": "/etc"}]}), \
             patch.object(admin, "_gold_source_blob") as reader:
            result = admin.gold_macro_status()
        reader.assert_not_called()
        self.assertEqual(result["status"], "source_comparison_unavailable")

    def test_non_exact_revision_rejected(self):
        with self.assertRaises(ValueError):
            admin.gold_macro_status("main")

    def test_registration(self):
        self.assertIn("gold_macro_status", admin.admin_capabilities()["tools"])


if __name__ == "__main__":
    unittest.main()
