"""Read-only readiness assessment; evidence must be independently verified by caller."""
from dataclasses import dataclass

@dataclass(frozen=True)
class ReadinessEvidence:
    wallet_identity_verified: bool = False
    parent_membership_verified: bool = False
    gold_isolation_verified: bool = False
    legacy_worker_stopped: bool = False
    exclusive_worker_lock_held: bool = False
    product_verified: bool = False
    leverage_verified: bool = False
    position_reconciled: bool = False
    journal_reconciled: bool = False
    operator_authorization_verified: bool = False

def assess(evidence):
    if type(evidence) is not ReadinessEvidence:
        raise ValueError("invalid readiness evidence")
    missing = [name for name in evidence.__dataclass_fields__
               if getattr(evidence, name) is not True]
    return {"missing": missing, "commissioning_ready": not missing,
            "execution_eligible": False}
