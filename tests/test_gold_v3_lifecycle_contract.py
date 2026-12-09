import itertools
import unittest
from recover_trading.gold_v3_lifecycle_contract import (
    AccountingState, ExecutionEvidence, SubmissionEvidence, observe_contract,
)


class GoldV3LifecycleContractTests(unittest.TestCase):
    def test_accounting_and_operator_declaration_do_not_change_execution(self):
        for execution, submission in itertools.product(ExecutionEvidence, SubmissionEvidence):
            baseline = observe_contract(execution, submission, AccountingState.COMPLETE)
            for accounting, owner in itertools.product(AccountingState, (False, True)):
                with self.subTest(execution=execution, submission=submission, accounting=accounting, owner=owner):
                    actual = observe_contract(execution, submission, accounting, owner_reported=owner)
                    self.assertEqual(actual.execution_state, baseline.execution_state)
                    self.assertIs(actual.accounting_state, accounting)
                    self.assertIs(actual.owner_reported_intervention, owner)
                    self.assertEqual(actual.execution_effect, "none")

    def test_unresolved_submission_never_classified_as_verified(self):
        for execution, submission in itertools.product(
            ExecutionEvidence, (SubmissionEvidence.UNKNOWN, SubmissionEvidence.PENDING)
        ):
            self.assertEqual(
                observe_contract(execution, submission, AccountingState.COMPLETE).execution_state,
                "submission_unresolved",
            )

    def test_unknown_attribution_not_converted_to_verified_flat(self):
        actual = observe_contract(
            ExecutionEvidence.ATTRIBUTION_UNKNOWN, SubmissionEvidence.RESOLVED,
            AccountingState.INCOMPLETE, owner_reported=True,
        )
        self.assertEqual(actual.execution_state, "execution_unresolved")

    def test_flat_observation_and_incomplete_accounting_can_coexist(self):
        actual = observe_contract(
            ExecutionEvidence.VERIFIED_FLAT, SubmissionEvidence.RESOLVED,
            AccountingState.INCOMPLETE,
        )
        self.assertEqual(actual.execution_state, "flat_observed_verified")
        self.assertIs(actual.accounting_state, AccountingState.INCOMPLETE)
        self.assertEqual(actual.execution_effect, "none")

    def test_open_observation_remains_open(self):
        actual = observe_contract(
            ExecutionEvidence.VERIFIED_OPEN, SubmissionEvidence.RESOLVED,
            AccountingState.DISPUTED, owner_reported=True,
        )
        self.assertEqual(actual.execution_state, "open_observed_verified")

    def test_missing_or_conflicting_evidence_stays_unresolved(self):
        for evidence in (ExecutionEvidence.INCOMPLETE, ExecutionEvidence.CONFLICT):
            actual = observe_contract(evidence, SubmissionEvidence.RESOLVED, AccountingState.COMPLETE)
            self.assertEqual(actual.execution_state, "execution_unresolved")

    def test_unavailable_observation_not_flat(self):
        actual = observe_contract(
            ExecutionEvidence.UNAVAILABLE, SubmissionEvidence.RESOLVED, AccountingState.COMPLETE
        )
        self.assertEqual(actual.execution_state, "observation_unavailable")

    def test_invalid_inputs_rejected(self):
        with self.assertRaises(TypeError):
            observe_contract("verified_flat", SubmissionEvidence.RESOLVED, AccountingState.COMPLETE)
        with self.assertRaises(TypeError):
            observe_contract(ExecutionEvidence.VERIFIED_FLAT, "resolved", AccountingState.COMPLETE)
        with self.assertRaises(TypeError):
            observe_contract(ExecutionEvidence.VERIFIED_FLAT, SubmissionEvidence.RESOLVED, "complete")
        with self.assertRaises(TypeError):
            observe_contract(ExecutionEvidence.VERIFIED_FLAT, SubmissionEvidence.RESOLVED,
                             AccountingState.COMPLETE, owner_reported=1)
