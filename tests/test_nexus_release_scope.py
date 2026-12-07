"""Deterministic dashboard-only source-scope checks; no broker or VM."""
import unittest
from scripts.check_nexustrade_release_scope import (
    ALLOWED_PATHS, REQUIRED_PATHS, check_changes)


class NexusReleaseScopeTests(unittest.TestCase):
    def candidate(self):
        return [("M", path) for path in sorted(REQUIRED_PATHS)]

    def test_expected_dashboard_reconciliation_paths_are_permitted(self):
        paths = self.candidate()
        paths.extend([
            ("A", "scripts/check_nexustrade_release_scope.py"),
            ("M", "tests/test_equity_monitor.py"),
            ("A", ".github/workflows/nexustrade-dashboard.yml"),
        ])
        result = check_changes(paths)
        self.assertEqual(result["status"], "dashboard_path_scope_verified")
        self.assertFalse(result["deployment_approved"])
        self.assertFalse(result["trading_or_service_mutation_approved"])

    def test_options_readonly_paths_do_not_authorize_execution(self):
        paths = [("A", name) for name in (
            "dashboard-next/src/OptionsWorkspace.tsx",
            "src/tradebot/dashboard_options_adapter.py",
            "tests/test_dashboard_options_adapter.py")]
        result = check_changes(self.candidate() + paths)
        self.assertFalse(result["deployment_approved"])
        self.assertFalse(result["trading_or_service_mutation_approved"])
        for path in ("recover_options_v1/execution.py", "ops/recover-options-qa.service", "src/tradebot/dashboard_options_trader.py"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Unapproved change paths"):
                check_changes(self.candidate() + paths + [("A", path)])

    def test_any_engine_service_secret_or_deployment_change_blocks(self):
        for path in (
            "src/tradebot/btc_v3.py",
            "src/tradebot/gold_v2.py",
            "src/tradebot/fire_execution.py",
            "deploy/recover-dashboard.service",
            "scripts/deploy_dashboard.sh",
            ".env",
            ".github/workflows/deploy.yml",
            "src/tradebot/dashboard_static/secret.txt",
        ):
            with self.subTest(path=path):
                with self.assertRaisesRegex(ValueError, "Unapproved change paths"):
                    check_changes(self.candidate() + [("M", path)])

    def test_deleted_or_renamed_paths_block_even_if_allowed(self):
        for status in ("D", "R100", "C100", "T"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ValueError, "Unapproved change paths"):
                    check_changes(self.candidate()
                                  + [(status, "src/tradebot/dashboard.py")])

    def test_required_assets_cannot_be_omitted(self):
        with self.assertRaisesRegex(ValueError, "Missing required candidate"):
            check_changes([("M", "src/tradebot/dashboard.py")])

    def test_no_commit_difference_is_not_a_candidate(self):
        with self.assertRaisesRegex(ValueError, "Empty release candidate"):
            check_changes([])

    def test_baseline_whitelist_contains_no_runtime_trading_modules(self):
        self.assertTrue(REQUIRED_PATHS <= ALLOWED_PATHS)
        self.assertFalse(any(path.endswith((".env", ".service"))
                             for path in ALLOWED_PATHS))
        self.assertNotIn("src/tradebot/fire_execution.py", ALLOWED_PATHS)


if __name__ == "__main__":
    unittest.main()
