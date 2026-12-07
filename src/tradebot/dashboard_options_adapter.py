"""Read only the fixed, sanitized Options QA export; never access a broker."""
import json
import math
import os
import re
import stat
import time
from pathlib import Path

MAX_BYTES = 65536
MAX_AGE = 130
REPORTS = ("research", "performance", "forward", "regime", "calibration")
ERROR_ALIASES = (*REPORTS, "monitor", "isolation", "margin_ws")

def number(v):
    return v if type(v) in (int, float) and math.isfinite(v) and v >= 0 else None

def fresh(v, now, limit):
    return number(v) is not None and 0 <= now-v <= limit

def count(v):
    return v if type(v) is int and 0 <= v <= 10**12 else None

def read_options_export(directory, *, now=None):
    now = time.time() if now is None else now
    unavailable = {"source": "sanitized_options_qa", "available": False,
                   "execution_effect": "none", "account_suffix": "4574"}
    try:
        # No caller-controlled file names; reject symlinks and special files.
        fd = os.open(Path(directory) / "options-qa.json",
                     os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return unavailable
            raw = stream.read(MAX_BYTES+1)
        if len(raw) > MAX_BYTES:
            return unavailable
        d = json.loads(raw)
        if (d.get("mode") != "sanitized_read_only_options_QA"
                or d.get("account_suffix") != "4574"
                or any(d.get(k) is not False for k in
                       ("execution_enabled", "autonomous_ready", "trading_controls_available"))
                or not fresh(d.get("observed_at"), now, MAX_AGE)):
            return unavailable
        healthy = (d.get("monitor_fresh") is True and d.get("diagnostic_ready") is True
                   and fresh(d.get("monitor_observed_at"), now, 1800))
        source = d.get("margin_mode_source")
        mode = d.get("explicit_margin_mode")
        verified = healthy and mode in ("portfolio", "isolated", "cross") and (
            source == "authenticated_rest" or
            (source == "authenticated_ws_flat_observation" and mode == "portfolio"
             and fresh(d.get("margin_ws_observed_at"), now, 86400)))
        balance = d.get("available_usd")
        if not isinstance(balance, str) or len(balance) > 40 or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?', balance):
            balance = None
        else:
            try:
                if not math.isfinite(float(balance)) or float(balance) < 0:
                    balance = None
            except ValueError:
                balance = None
        reports = {}
        for key in REPORTS:
            r = d.get("analytics", {}).get(key, {})
            ok = (r.get("available") is True and r.get("actual_trading_profitability") is False
                  and fresh(r.get("observed_at"), now, 86400))
            reports[key] = {"available": ok, "observed_at": r.get("observed_at") if ok else None,
                            "values": {k: count(r.get("values", {}).get(k))
                                       for k in ("evaluated", "observations", "settled", "pending", "overdue")} if ok else {}}
        blockers = {}
        for key in ("B1","B2","B3","B4","B5","B6","B7"):
            status = d.get("blockers", {}).get(key, {}).get("status")
            blockers[key] = status if status in ("PARTIAL", "BLOCKED") else "UNKNOWN"
        if not verified:
            blockers["B1"] = "BLOCKED"
        errors = d.get("report_errors")
        error_count = (len(errors) if isinstance(errors, dict) and set(errors) <= set(ERROR_ALIASES) else None)
        return {**unavailable, "available": True, "observed_at": d["observed_at"],
                "diagnostic_ready": healthy, "available_usd": balance if healthy else None,
                "positions": count(d.get("positions")) if healthy else None,
                "pending_orders": count(d.get("pending_orders")) if healthy else None,
                "margin_mode": mode if verified else None,
                "margin_mode_source": source if verified else None,
                "margin_ws_observed_at": d.get("margin_ws_observed_at") if verified and source == "authenticated_ws_flat_observation" else None,
                "account_mapping_verified": d.get("account_mapping_verified") is True,
                "actual_multi_leg_margin_verified": False,
                "execution_enabled": False, "autonomous_ready": False,
                "report_error_count": error_count, "blockers": blockers, "analytics": reports}
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        return unavailable
