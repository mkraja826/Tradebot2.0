"""Offline lifecycle contract for the proposed Gold V3 architecture.

Synthetic inputs model outcomes of an independent execution verifier.
They are not evidence or authentication. Never import this contract into
a live controller or use its output to authorize an order or journal update.
"""
from dataclasses import dataclass
from enum import Enum


class ExecutionEvidence(Enum):
    VERIFIED_FLAT = "verified_flat"
    VERIFIED_OPEN = "verified_open"
    ATTRIBUTION_UNKNOWN = "attribution_unknown"
    INCOMPLETE = "incomplete"
    CONFLICT = "conflict"
    UNAVAILABLE = "unavailable"


class SubmissionEvidence(Enum):
    RESOLVED = "resolved"
    UNKNOWN = "unknown"
    PENDING = "pending"


class AccountingState(Enum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    DISPUTED = "disputed"


@dataclass(frozen=True)
class LifecycleObservation:
    execution_state: str
    accounting_state: AccountingState
    owner_reported_intervention: bool
    execution_effect: str = "none"


def observe_contract(execution, submission, accounting, *, owner_reported=False):
    """Model independent state dimensions without granting permissions."""
    if not isinstance(execution, ExecutionEvidence):
        raise TypeError("invalid synthetic execution evidence")
    if not isinstance(submission, SubmissionEvidence):
        raise TypeError("invalid synthetic submission evidence")
    if not isinstance(accounting, AccountingState):
        raise TypeError("invalid accounting state")
    if type(owner_reported) is not bool:
        raise TypeError("invalid operator declaration")
    if submission is not SubmissionEvidence.RESOLVED:
        state = "submission_unresolved"
    elif execution is ExecutionEvidence.VERIFIED_FLAT:
        state = "flat_observed_verified"
    elif execution is ExecutionEvidence.VERIFIED_OPEN:
        state = "open_observed_verified"
    elif execution is ExecutionEvidence.UNAVAILABLE:
        state = "observation_unavailable"
    else:
        state = "execution_unresolved"
    return LifecycleObservation(state, accounting, owner_reported)
