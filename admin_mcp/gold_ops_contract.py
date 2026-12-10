"""Offline Gold operation intent and state binding.

No broker calls, journal writes, service commands, or execution authorization.
Only a future authenticated backend may supply independently verified state.
Caller-provided booleans, exports and digests are never proof of that state.
"""
import hashlib
import json
import re


OPERATIONS = ("pause_entries", "resume_entries", "restart", "reconcile")
STATE_FIELDS = frozenset({
    "symbol", "environment", "observed_at", "release_commit", "state_digest",
    "account_identity_verified", "exclusive_controller_verified",
    "protective_management_verified", "entry_control_verified",
    "inflight_state_verified", "reconciliation_verified",
    "authoritative_evidence_verified", "supported_recovery_verified",
    "independent_review_verified", "rollback_verified",
    "evidence_digest",
})
INTENT_FIELDS = frozenset({"action", "release_commit", "state_digest", "evidence_digest"})
BASE_CHECKS = (
    "account_identity_verified", "exclusive_controller_verified",
    "protective_management_verified", "entry_control_verified", "inflight_state_verified",
)
EXTRA_CHECKS = {
    "pause_entries": (),
    "resume_entries": ("reconciliation_verified", "authoritative_evidence_verified",
                       "independent_review_verified"),
    "restart": ("reconciliation_verified", "authoritative_evidence_verified",
                "independent_review_verified", "rollback_verified"),
    "reconcile": ("authoritative_evidence_verified", "supported_recovery_verified",
                  "independent_review_verified", "rollback_verified"),
}


def _hex(value, size):
    return type(value) is str and re.fullmatch("[0-9a-f]{" + str(size) + "}", value) is not None


def _digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"),
                     ensure_ascii=True, allow_nan=False).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def validate_intent(intent):
    """Strict transport-neutral schema; callers cannot supply verification flags."""
    if type(intent) is not dict or set(intent) != INTENT_FIELDS:
        raise ValueError("invalid intent fields")
    action = intent["action"]
    if type(action) is not str or action not in OPERATIONS:
        raise ValueError("unsupported Gold operation")
    if not _hex(intent["release_commit"], 40) or not _hex(intent["state_digest"], 64):
        raise ValueError("exact release and state digest required")
    evidence = intent["evidence_digest"]
    if action != "pause_entries":
        if not _hex(evidence, 64):
            raise ValueError("exact evidence digest required")
    elif evidence is not None:
        raise ValueError("unexpected pause evidence argument")
    return dict(intent)


def assess_intent(intent, observed, *, now, max_age=30):
    """Pure preflight of a synthetic or trusted backend observation.

    Even an assessment with no missing prerequisites does not authorize an
    operation. Approval, verified state provenance, transactional recheck and
    an actual supported executor are outside this module.
    """
    intent = validate_intent(intent)
    if type(now) is not int or type(max_age) is not int or not 1 <= max_age <= 60:
        raise ValueError("invalid observation clock")
    result = {"action": intent["action"], "symbol": "XAUTUSD",
              "status": "prerequisites_unverified", "missing": [],
              "binding_digest": None, "operation_authorized": False,
              "execution_effect": "none"}
    if type(observed) is not dict or set(observed) != STATE_FIELDS:
        return dict(result, missing=["trusted_observation_schema"])
    failures = []
    if observed["symbol"] != "XAUTUSD" or observed["environment"] != "demo":
        failures.append("gold_demo_scope")
    age = observed["observed_at"]
    if type(age) is not int or not 0 <= now - age <= max_age:
        failures.append("observation_freshness")
    if not _hex(observed["release_commit"], 40) or observed["release_commit"] != intent["release_commit"]:
        failures.append("release_binding")
    if not _hex(observed["state_digest"], 64) or observed["state_digest"] != intent["state_digest"]:
        failures.append("state_binding")
    if intent["action"] != "pause_entries" and (
            not _hex(observed["evidence_digest"], 64) or observed["evidence_digest"] != intent["evidence_digest"]):
        failures.append("evidence_binding")
    for flag in BASE_CHECKS + EXTRA_CHECKS[intent["action"]]:
        if observed[flag] is not True:
            failures.append(flag)
    if failures:
        return dict(result, missing=failures)
    # Bind the entire validated observation, not just a caller-selected ID.
    if any(type(observed[k]) is not bool for k in STATE_FIELDS if k.endswith("_verified")):
        return dict(result, missing=["observation_flag_types"])
    if observed["evidence_digest"] is not None and not _hex(observed["evidence_digest"], 64):
        return dict(result, missing=["observation_evidence_type"])
    return dict(result, status="offline_preconditions_satisfied",
                binding_digest=_digest({"intent": intent, "observation": observed}))


def recheck_binding(intent, observed, expected_digest, *, now, max_age=30):
    """Detect stale or changed observations before a future authorized operation."""
    if not _hex(expected_digest, 64):
        raise ValueError("exact binding digest required")
    result = assess_intent(intent, observed, now=now, max_age=max_age)
    return dict(result, binding_matches=result["binding_digest"] == expected_digest)
