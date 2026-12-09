import unittest
from recover_trading.gold_v2_operator_review import REQUIRED, prepare_review_packet


class OperatorReviewPacketTests(unittest.TestCase):
    def setUp(self):
        self.evidence = {role: ("synthetic:" + role).encode() for role in REQUIRED}

    def test_complete_packet_never_grants_ownership(self):
        result = prepare_review_packet(self.evidence)
        self.assertEqual(result["review_status"], "unverified")
        self.assertFalse(result["attribution_verified"])
        self.assertEqual(result["execution_effect"], "none")
        self.assertEqual(len(result["artifact_sha256"]), len(REQUIRED))

    def test_operator_statement_cannot_substitute_for_receipt(self):
        del self.evidence["closing_receipts"]
        result = prepare_review_packet(self.evidence)
        self.assertEqual(result["review_status"], "incomplete")
        self.assertEqual(result["missing_roles"], ["closing_receipts"])

    def test_duplicate_artifact_rejected_as_complete(self):
        self.evidence["closing_receipts"] = self.evidence["entry_receipt"]
        result = prepare_review_packet(self.evidence)
        self.assertTrue(result["duplicate_artifacts"])
        self.assertEqual(result["review_status"], "incomplete")

    def test_unknown_role_rejected(self):
        self.evidence["force_close"] = b"yes"
        with self.assertRaises(ValueError):
            prepare_review_packet(self.evidence)

    def test_empty_artifact_rejected(self):
        self.evidence["entry_receipt"] = b" "
        with self.assertRaises(ValueError):
            prepare_review_packet(self.evidence)

    def test_content_change_changes_digest(self):
        before = prepare_review_packet(self.evidence)
        self.evidence["operator_statement"] = b"changed statement"
        after = prepare_review_packet(self.evidence)
        self.assertNotEqual(before["artifact_sha256"], after["artifact_sha256"])
        self.assertFalse(after["attribution_verified"])
