"""Read-only NexusTrade dashboard release probe: only GETs and redacted output.

Run from an authorized host after a candidate dashboard-only deployment:
  python scripts/verify_nexustrade_dashboard_endpoint.py \
    --base-url http://127.0.0.1:18766

An inaccessible endpoint or incomplete signed-account evidence fails closed.
This never reads credentials, sends orders, or modifies host/service state.
"""
from argparse import ArgumentParser
from datetime import datetime, timezone
from json import JSONDecodeError, loads, dumps
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ProbeError(RuntimeError):
    """A dashboard is not ready for signed financial QA."""


_ASSETS = ("/nexus-date-ranges.js", "/performance.js")
_ENDPOINT = "/api/isolated/performance"
_INCEPTION = datetime(2026, 11, 30, 18, 30, tzinfo=timezone.utc)
_MAX_EVIDENCE_AGE_SECONDS = 15 * 60
_WALLET_HISTORY_STATUSES = frozenset({
    "complete_signed_history", "history_unavailable",
    "history_horizon_exceeded", "before_inception",
})
_TRADE_HISTORY_STATUSES = frozenset({
    "complete_signed_official_trade_cohorts", "complete_official_receipts",
    "official_trade_evidence_unavailable", "official_receipt_limit_exceeded",
    "ledger_scan_limit_exceeded", "history_horizon_exceeded",
    "before_inception",
})


def _require_fresh(value, label, now):
    age = (now - value).total_seconds()
    if not 0 <= age <= _MAX_EVIDENCE_AGE_SECONDS:
        raise ProbeError(label + ": broker evidence is stale or future dated")



def _iso(value, label):
    if not isinstance(value, str):
        raise ProbeError(label + ": missing timestamp")
    try:
        time = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ProbeError(label + ": malformed timestamp") from exc
    if time.tzinfo is None:
        raise ProbeError(label + ": missing timezone")
    return time.astimezone(timezone.utc)


def _get(base, path, timeout, limit):
    try:
        with urlopen(Request(base + path, method="GET",
                             headers={"Accept": "*/*",
                                      "User-Agent": "NexusTradeReadOnlyQA/1"}),
                     timeout=timeout) as response:
            if response.status != 200:
                raise ProbeError(path + ": unexpected HTTP status")
            mime = response.headers.get_content_type()
            body = response.read(limit + 1)
            if len(body) > limit:
                raise ProbeError(path + ": response exceeded bound")
            return mime, body
    except HTTPError as exc:
        raise ProbeError(path + ": HTTP " + str(exc.code)) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ProbeError(path + ": connection unavailable") from exc


def verify(base_url, *, timeout=8):
    """Return only sanitized completion metadata, never balances or trades."""
    parts = urlsplit(base_url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username or parts.password or
            parts.path not in ("", "/") or parts.query or parts.fragment):
        raise ProbeError("base URL must be an http(s) origin without credentials")
    base = parts.scheme + "://" + parts.netloc

    for asset in _ASSETS:
        mime, _ = _get(base, asset, timeout, 1024 * 1024)
        if mime not in ("text/javascript", "application/javascript"):
            raise ProbeError(asset + ": missing JavaScript asset")

    mime, raw = _get(base, _ENDPOINT, timeout, 1024 * 1024)
    if mime != "application/json":
        raise ProbeError(_ENDPOINT + ": JSON endpoint returned " + mime)
    try:
        report = loads(raw)
    except (JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise ProbeError(_ENDPOINT + ": malformed JSON") from exc
    if not isinstance(report, dict):
        raise ProbeError(_ENDPOINT + ": report must be an object")
    if (report.get("mode") != "read_only" or
            report.get("source") != "isolated_signed_broker_performance"):
        raise ProbeError(_ENDPOINT + ": invalid read-only source")
    if report.get("stale") is True:
        raise ProbeError(_ENDPOINT + ": evidence is stale")
    checked = _iso(report.get("checked_at"), "checked_at")
    now = datetime.now(timezone.utc)
    _require_fresh(checked, "checked_at", now)
    accounts = report.get("accounts")
    if not isinstance(accounts, dict) or set(accounts) != {"BTC", "GOLD"}:
        raise ProbeError(_ENDPOINT + ": BTC/GOLD isolation missing")
    summaries = {}
    for label, symbol in (("BTC", "BTCUSD"), ("GOLD", "XAUTUSD")):
        account = accounts[label]
        if not isinstance(account, dict):
            raise ProbeError(label + ": invalid account report")
        if account.get("status") != "complete_broker_window":
            raise ProbeError(label + ": signed broker window unavailable")
        if account.get("symbol") != symbol:
            raise ProbeError(label + ": wrong isolated market")
        inception = _iso(account.get("official_inception"),
                         label + " inception")
        if inception != _INCEPTION:
            raise ProbeError(label + ": incorrect December 1 boundary")
        if (account.get("official_wallet_date_basis")
                != "signed_broker_posting_time" or
                account.get("official_trade_date_basis")
                != "fire_request_recorded_at_ist" or
                account.get("official_trade_excludes_pre_inception_requests")
                is not True):
            raise ProbeError(label + ": inception provenance missing")
        _iso(account.get("window_start"), label + " window start")
        as_of = _iso(account.get("as_of"), label + " broker as_of")
        _require_fresh(as_of, label + " broker as_of", now)
        wallet_status = account.get("official_since_inception_status")
        trade_status = account.get("official_trade_history_status")
        if (wallet_status not in _WALLET_HISTORY_STATUSES or
                trade_status not in _TRADE_HISTORY_STATUSES):
            raise ProbeError(label + ": historical evidence status missing or unrecognized")
        summaries[label] = {
            "symbol": symbol,
            "broker_window": "complete",
            "historical_wallet": wallet_status,
            "historical_trades": trade_status,
        }
    return {"result": "endpoint_schema_verified",
            "checked_at": checked.isoformat(),
            "assets": list(_ASSETS),
            "accounts": summaries,
            "wallet_and_trade_profitability_equivalent": False,
            "verified_account_profitability": False}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--timeout", type=float, default=8.0)
    args = parser.parse_args()
    try:
        if not 0.5 <= args.timeout <= 30:
            raise ProbeError("timeout out of bounds")
        print(dumps(verify(args.base_url, timeout=args.timeout),
                    indent=2, sort_keys=True))
    except ProbeError as exc:
        print(dumps({"result": "release_gate_blocked",
                     "reason": str(exc)}, sort_keys=True))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
