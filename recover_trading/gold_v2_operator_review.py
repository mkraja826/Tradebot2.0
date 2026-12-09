"""Offline evidence inventory for operator-assisted Gold reconciliation.

This module does not authenticate evidence, establish order ownership, change
journal state, or grant execution permission. Keep evidence in private storage;
the inventory contains digests only.
"""
from hashlib import sha256
from collections.abc import Mapping

REQUIRED = (
    "entry_receipt",
    "position_observations",
    "closing_receipts",
    "complete_fill_history",
    "terminal_account_snapshot",
    "submission_journal_snapshot",
    "operator_statement",
)


def prepare_review_packet(evidence: Mapping[str, bytes]) -> dict:
    """Inventory distinct evidence artifacts; presence is not verification."""
    if not isinstance(evidence, Mapping):
        raise TypeError("expected evidence mapping")
    if set(evidence) - set(REQUIRED):
        raise ValueError("unknown evidence role")
    missing = []
    digests = {}
    for role in REQUIRED:
        if role not in evidence:
            missing.append(role)
            continue
        value = evidence[role]
        if not isinstance(value, bytes) or not value.strip():
            raise ValueError("invalid evidence artifact")
        digests[role] = sha256(value).hexdigest()
    duplicates = len(set(digests.values())) != len(digests)
    return {
        "schema_version": 1,
        "review_status": "incomplete" if missing or duplicates else "unverified",
        "missing_roles": missing,
        "duplicate_artifacts": duplicates,
        "artifact_sha256": digests,
        "attribution_verified": False,
        "execution_effect": "none",
    }
