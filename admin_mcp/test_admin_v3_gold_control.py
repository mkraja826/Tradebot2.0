"""Credential-free tests for preliminary Gold operational preflights."""
import unittest
from unittest.mock import patch
from admin_mcp import tb2_admin as admin


class AdminV3GoldControlTests(unittest.TestCase):
    def test_running_service_is_not_control_readiness(self):
        with patch.object(admin, "gold_execution_health", return_value={
            "service_running": True, "runtime_fresh": True, "controller_status": "observed",
            "execution_readiness": "unconfirmed"}), patch.object(
            admin, "gold_reconciliation_evidence", return_value={"runtime_fresh": True}):
            status = admin.gold_control_status()
        self.assertTrue(status["service_running"])
        self.assertEqual(status["entry_pause_state"], "unverified")
        self.assertEqual(status["protective_management_state"], "unverified")
        self.assertFalse(status["control_requests_enabled"])

    def test_stale_observations_not_presented_as_current(self):
        with patch.object(admin, "gold_execution_health", return_value={
            "runtime_fresh": False, "controller_status": "old", "execution_readiness": "blocked"}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={
                 "runtime_fresh": False, "reported_blocker": "old_blocker"}):
            status = admin.gold_control_status()
        self.assertIsNone(status["reported_controller_status"])
        self.assertIsNone(status["reported_blocker"])
        self.assertEqual(status["execution_readiness"], "unconfirmed")

    def test_unavailable_health_fails_closed(self):
        with patch.object(admin, "gold_execution_health", side_effect=OSError("unavailable")):
            status = admin.gold_control_status()
        self.assertIsNone(status["service_running"])
        self.assertFalse(status["control_backend_verified"])
        self.assertEqual(status["execution_effect"], "none")

    def test_resume_requires_authoritative_evidence(self):
        with patch.object(admin, "gold_execution_health", return_value={"runtime_fresh": True}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={
                 "runtime_fresh": True, "historical_ownership_verified": False,
                 "recovery_verified": False, "reported_blocker": "unattributed_fill"}):
            result = admin.gold_resume_preflight()
        self.assertFalse(result["operation_authorized"])
        self.assertEqual(result["reported_blocker"], "unattributed_fill")
        self.assertEqual({c["check"]: c["state"] for c in result["checks"]}[
            "historical_episode_reconciliation"], "unverified")

    def test_restart_has_separate_continuity_requirements(self):
        with patch.object(admin, "gold_execution_health", return_value={}), \
             patch.object(admin, "gold_reconciliation_evidence", return_value={}):
            result = admin.gold_restart_preflight()
        checks = {c["check"] for c in result["checks"]}
        self.assertIn("protective_management_continuity", checks)
        self.assertIn("exclusive_controller_ownership_and_inflight_operation_state", checks)
        self.assertFalse(result["operation_authorized"])
        self.assertEqual(result["execution_effect"], "none")

    def test_registration(self):
        names = admin.admin_capabilities()["tools"]
        for name in ("gold_control_status", "gold_resume_preflight", "gold_restart_preflight"):
            self.assertIn(name, names)


if __name__ == "__main__":
    unittest.main()
