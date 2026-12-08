"""Offline broker READ recovery policy. No I/O, order methods or runtime wiring."""
from dataclasses import dataclass
from math import isfinite

_TRANSIENT = frozenset({408, 429, 500, 502, 503, 504})


@dataclass(frozen=True)
class ReadRecovery:
    failures: int = 0
    retry_at: float = 0.0
    state: str = "unverified"
    last_status: int | None = None
    observed_at: float = 0.0

    def _check_time(self, now):
        if type(now) not in (int, float) or not isfinite(now) or now < self.observed_at:
            raise ValueError("invalid_monotonic_observation")

    def read_due(self, now):
        """Advisory timing for GET probes only, never execution eligibility."""
        self._check_time(now)
        return self.state != "operator_review" and now >= self.retry_at

    def failed(self, now, *, status=None, network_error=False, retry_after=None):
        self._check_time(now)
        if status is not None and (type(status) is not int or not 400 <= status <= 599):
            raise ValueError("invalid_http_status")
        if type(network_error) is not bool or (status is not None and network_error):
            raise ValueError("ambiguous_error")
        if retry_after is not None and (
            type(retry_after) not in (int, float) or not isfinite(retry_after) or retry_after < 0
        ):
            raise ValueError("invalid_retry_after")
        count = min(self.failures + 1, 32)
        # Authentication, invalid requests and unknown failures are not retried blindly.
        if self.state == "operator_review" or not (
            status in _TRANSIENT or (status is None and network_error)
        ):
            return ReadRecovery(count, now, "operator_review", status, now)
        delay = min(120, 5 * 2 ** min(count - 1, 5))
        # Never retry earlier than a valid server-provided delay, even beyond local cap.
        delay = max(delay, retry_after or 0)
        return ReadRecovery(count, now + delay, "degraded", status, now)

    def probe_succeeded(self, now):
        """One successful read cannot establish complete account recovery."""
        self._check_time(now)
        if self.state == "operator_review":
            return self
        if not self.read_due(now):
            return self
        return ReadRecovery(self.failures, now, "reconciling", self.last_status, now)

    def reconciled(self, now, *, identity, positions, orders, history, protection):
        """Only complete, freshly validated observations clear the research latch.

        Callers must validate evidence freshness and scope independently. This
        prototype returns no authorization and cannot submit, amend or cancel.
        """
        self._check_time(now)
        if self.state != "reconciling":
            return self
        if not all(x is True for x in (identity, positions, orders, history, protection)):
            return ReadRecovery(self.failures, now, "reconciling", self.last_status, now)
        return ReadRecovery(0, now, "observed_recovered", None, now)
