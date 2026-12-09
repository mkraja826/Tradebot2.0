"""Synthetic state-binding regressions; no live operation or credentials."""
import unittest
from admin_mcp import gold_ops_contract as contract


class GoldOpsContractTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.state = {k: True for k in contract.STATE_FIELDS if k.endswith("_verified")}
        self.state.update(symbol="XAUTUSD", environment="demo", observed_at=999,
                          release_commit="a"*40, state_digest="b"*64,
                          evidence_digest="c"*64)

    def intent(self, action):
        return {"action": action, "release_commit": "a"*40, "state_digest": "b"*64,
                "evidence_digest": None if action == "pause_entries" else "c"*64}

    def assess(self, action, state=None):
        return contract.assess_intent(self.intent(action), self.state if state is None else state,
                                      now=self.now)

    def test_valid_synthetic_preflight_does_not_authorize(self):
        for action in contract.OPERATIONS:
            result = self.assess(action)
            self.assertEqual(result["status"], "offline_preconditions_satisfied")
            self.assertFalse(result["operation_authorized"])
            self.assertEqual(result["execution_effect"], "none")

    def test_pause_requires_management_continuity(self):
        self.state["protective_management_verified"] = False
        self.assertIn("protective_management_verified", self.assess("pause_entries")["missing"])

    def test_resume_rejects_unresolved_episode(self):
        self.state["reconciliation_verified"] = False
        self.assertIn("reconciliation_verified", self.assess("resume_entries")["missing"])

    def test_recovery_rejects_unverified_contract(self):
        self.state["supported_recovery_verified"] = False
        self.assertIn("supported_recovery_verified", self.assess("reconcile")["missing"])

    def test_restart_requires_rollback(self):
        self.state["rollback_verified"] = False
        self.assertIn("rollback_verified", self.assess("restart")["missing"])

    def test_stale_future_and_non_demo_observations(self):
        for age in (900, 1001):
            state = dict(self.state, observed_at=age)
            self.assertIn("observation_freshness", self.assess("resume_entries", state)["missing"])
        self.assertIn("gold_demo_scope", self.assess("resume_entries", dict(self.state, environment="live"))["missing"])

    def test_state_release_and_evidence_mismatch(self):
        state = dict(self.state, state_digest="d"*64, release_commit="e"*40, evidence_digest="f"*64)
        self.assertTrue({"state_binding", "release_binding", "evidence_binding"}.issubset(
            self.assess("reconcile", state)["missing"]))

    def test_recheck_detects_changed_or_stale_state(self):
        intent = self.intent("resume_entries")
        digest = self.assess("resume_entries")["binding_digest"]
        self.assertTrue(contract.recheck_binding(intent, self.state, digest, now=1000)["binding_matches"])
        changed = dict(self.state, observed_at=1000)
        self.assertFalse(contract.recheck_binding(intent, changed, digest, now=1000)["binding_matches"])
        self.assertFalse(contract.recheck_binding(intent, self.state, digest, now=1100)["binding_matches"])

    def test_caller_cannot_supply_verification_flags(self):
        with self.assertRaises(ValueError):
            contract.validate_intent(dict(self.intent("reconcile"), independent_review_verified=True))

    def test_unrecognized_operations_rejected(self):
        with self.assertRaises(ValueError):
            contract.validate_intent(self.intent("force_clear"))

    def test_unknown_observation_schema_rejected(self):
        self.state.pop("account_identity_verified")
        self.assertEqual(self.assess("pause_entries")["missing"], ["trusted_observation_schema"])

    def test_non_boolean_verification_flag_rejected(self):
        self.state["reconciliation_verified"] = 1
        self.assertIn("reconciliation_verified", self.assess("resume_entries")["missing"])


if __name__ == "__main__":
    unittest.main()
