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


# Only the fixed endpoint categories emitted by the authenticated GET transport.
_ENDPOINTS = frozenset(("/v2/profile", "/v2/wallet/balances", "/v2/positions",
    "/v2/orders", "/v2/products", "/v2/positions/margined", "/v2/products/BTCUSD",
    "/v2/products/84/orders/leverage", "/v2/tickers/BTCUSD", "/v2/fills",
    "/v2/orders/history", "/v2/orders/detail"))


def read_failure_fields(exc):
    """Bounded metadata for tagged GET failures, never exception text or URL."""
    from urllib.error import HTTPError, URLError
    endpoint = getattr(exc, "recover_read_endpoint", None)
    if type(endpoint) is not str or endpoint not in _ENDPOINTS:
        return {}
    if not isinstance(exc, (HTTPError, URLError, TimeoutError)):
        return {}
    status = exc.code if isinstance(exc, HTTPError) else None
    if status is not None and (type(status) is not int or not 400 <= status <= 599):
        status = None
    return dict(broker_read_endpoint=endpoint, broker_read_http_status=status,
                broker_read_network_error=not isinstance(exc, HTTPError))


class ReadRecoveryObserver:
    """Advisory-only runtime projection; never suppress reads or engine cycles.

    State is process-local. This is not a persistent circuit breaker and cannot
    authorize execution. Existing broker journal and engine gates remain primary.
    """
    def __init__(self, *, clock=None):
        import time
        self.clock = clock or time.monotonic
        self.state = ReadRecovery()

    def observe(self, report):
        now = self.clock()
        if report.get("broker_read_endpoint") in _ENDPOINTS:
            self.state = self.state.failed(
                now, status=report.get("broker_read_http_status"),
                network_error=report.get("broker_read_network_error") is True)
        elif (report.get("account_snapshot_status") == "observed"
              and report.get("broker_journal_status") == "observed"
              and report.get("engine_error_type") is None
              and report.get("engine_status") is not None
              and report.get("engine_status") != "blocked"):
            self.state = self.state.probe_succeeded(now)
            self.state = self.state.reconciled(now,
                identity=all(report.get(k) is True for k in (
                    "account_identity_verified", "parent_membership_verified",
                    "gold_main_isolation_verified")),
                positions=report.get("account_snapshot_status") == "observed",
                orders=report.get("account_snapshot_status") == "observed",
                history=report.get("broker_journal_current") is True,
                protection=report.get("protection_structure_verified") is True)
        # Retry timing is advice only: never used to gate engine work or retry writes.
        report.update(broker_read_recovery_state=self.state.state,
            broker_read_failure_count=self.state.failures,
            broker_read_retry_due=self.state.read_due(now),
            broker_read_retry_delay_seconds=max(0, int(__import__("math").ceil(self.state.retry_at-now))),
            broker_read_recovery_advisory_only=True)
        return report
