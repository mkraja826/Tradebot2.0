"""Offline tests for the consolidated Admin V3 operational discovery layer."""
import unittest
from unittest.mock import Mock, patch
from admin_mcp import tb2_admin as admin


class AdminV3DiscoveryTests(unittest.TestCase):
    def test_inventory_does_not_infer_commit_from_release_name(self):
        output = {"exit_code": 0, "stdout": (
            "LoadState=loaded\nActiveState=active\nSubState=running\nMainPID=123\n"
            "NRestarts=0\nWorkingDirectory=/opt/recover-gold/releases/gold-v21-management-window-05\n"),
            "stderr": ""}
        with patch.object(admin, "command", return_value=output) as command, \
             patch.object(admin, "source_revision", return_value={"status": "verified", "commit": "a"*40}), \
             patch.object(admin.os, "open", side_effect=FileNotFoundError):
            report = admin.active_release_inventory()
        self.assertEqual(len(report["services"]), 3)
        self.assertEqual(command.call_count, 3)
        self.assertEqual(report["execution_effect"], "none")
        for row in report["services"]:
            self.assertFalse(row["runtime_commit_verified"])
            self.assertEqual(row["MainPID"], 123)
            self.assertIsNone(row["manifest_sha256"])

    def test_unexpected_release_path_is_not_read(self):
        output = {"exit_code": 0, "stdout": "WorkingDirectory=/etc\n", "stderr": ""}
        with patch.object(admin, "command", return_value=output), \
             patch.object(admin, "source_revision", return_value={"status": "verified"}), \
             patch.object(admin.os, "open") as open_file:
            report = admin.active_release_inventory()
        open_file.assert_not_called()
        self.assertTrue(all(row["release_directory"] is None for row in report["services"]))

    def test_failed_service_observation_is_unavailable(self):
        with patch.object(admin, "command", return_value={"exit_code": 1, "stdout": "", "stderr": "failed"}), \
             patch.object(admin, "source_revision", return_value={"status": "source_verification_failed"}):
            report = admin.active_release_inventory()
        self.assertTrue(all(row["status"] == "unavailable" for row in report["services"]))

    def test_missing_resources_and_regression_paths_are_explicit(self):
        manager = Mock()
        manager.inspect.return_value = {"databases": [], "configurations": {},
            "cleanup_profiles": [], "public_verifier_ready": False, "approval": "authenticated_connector"}
        with patch.object(admin, "source_revision", return_value={"status": "verified"}), \
             patch.object(admin, "command", return_value={"exit_code": 0, "stdout": "", "stderr": ""}), \
             patch.object(admin, "gold_execution_health", return_value={"runtime_fresh": False}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={"historical_ownership_verified": False, "recovery_verified": False}):
            report = admin._project_blocker_report(manager, Mock())
        codes = {row["code"] for row in report["blockers"]}
        self.assertEqual(codes, {"admin_test_source", "database_resources", "configuration_resources",
            "cleanup_resources", "independent_release_verifier", "gold_runtime_evidence", "gold_reconciliation"})
        self.assertEqual(report["execution_effect"], "none")
        manager.inspect.assert_called_once_with("capabilities", {})
        manager.request.assert_not_called()
        manager.execute.assert_not_called()

    def test_passkey_mode_has_distinct_verifier_requirements(self):
        manager = Mock()
        manager.inspect.return_value = {"databases": ["snapshot"], "configurations": {"sample": []},
            "cleanup_profiles": ["cache"], "approval": "exact_transaction_passkey",
            "public_verifier_ready": False}
        with patch.object(admin, "source_revision", return_value={"status": "verified"}), \
             patch.object(admin, "command", return_value={"exit_code": 0, "stdout": ""}), \
             patch.object(admin, "gold_execution_health", return_value={"runtime_fresh": True}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={}):
            report = admin._project_blocker_report(manager, Mock())
        states = {row["code"]: row["state"] for row in report["blockers"]}
        self.assertEqual(states["host_passkey_verifier"], "missing")
        self.assertEqual(states["independent_release_verifier"], "unknown")

    def test_resource_failure_is_unknown_without_raw_error(self):
        manager = Mock()
        manager.inspect.side_effect = RuntimeError("sensitive internal diagnostic")
        with patch.object(admin, "source_revision", return_value={"status": "source_verification_failed"}), \
             patch.object(admin, "gold_execution_health", return_value={}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={}):
            report = admin._project_blocker_report(manager)
        self.assertNotIn("sensitive internal diagnostic", str(report))
        self.assertIn({"code": "host_resources", "state": "unknown",
            "detail": "Dedicated host resource inventory unavailable."}, report["blockers"])

    def test_registration(self):
        names = admin.admin_capabilities()["tools"]
        self.assertIn("active_release_inventory", names)
        self.assertIn("project_blocker_report", names)


if __name__ == "__main__":
    unittest.main()
