"""Allowlisted health snapshot reader; never invokes system tools or reads logs."""
import json
import math
from pathlib import Path
import time

SERVICES = {
 "recover-btc-v3-demo.service": "Bitcoin bot",
 "recover-gold-v2-mark-demo.service": "Gold bot",
 "recover-gold-v2-mark-hybrid.service": "Gold hybrid worker",
 "nexustrade-dashboard.service": "Dashboard",
 "recover-chart-feed.service": "Live chart feed",
 "recover-dashboard-current-export.service": "Account observations",
 "recover-dashboard-wallet-export.service": "Wallet export",
 "tb2-gold-qa-export.service": "Gold QA export",
}

def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None

def integer(value):
    try:
        return number(int(value)) if not isinstance(value, bool) else None
    except (TypeError, ValueError, OverflowError):
        return None

def read_health_export(directory, *, now=None):
    now = time.time() if now is None else now
    unavailable = {"mode": "read_only", "source": "sanitized_vm_health", "available": False,
                   "stale": True, "services": [], "execution_effect": "none"}
    try:
        with (Path(directory) / "health.json").open("rb") as stream:
            raw = stream.read(128001)
        if len(raw) > 128000:
            return unavailable
        data = json.loads(raw)
        stamp = number(data.get("generated"))
        if data.get("source") != "sanitized_vm_health" or data.get("execution_effect") != "none" or stamp is None or not -30 <= now-stamp <= 130:
            return unavailable
        def capacity(key):
            row = data.get(key) or {}
            total, free = number(row.get("total_bytes")), number(row.get("available_bytes"))
            if total is None or free is None or total <= 0 or free > total:
                return None
            return {"total_bytes": total, "available_bytes": free, "used_percent": (total-free)/total*100}
        services = []
        for unit, label in SERVICES.items():
            rows = [r for r in data.get("services", []) if isinstance(r, dict) and r.get("unit") == unit]
            row = rows[0] if len(rows) == 1 else {}
            state = row.get("state") or {}
            active = state.get("ActiveState")
            active = active if active in ("active", "inactive", "failed", "activating", "deactivating", "reloading") else "unknown"
            result = state.get("Result")
            result = result if result in ("success", "exit-code", "signal", "timeout", "watchdog", "resources", "start-limit-hit") else "unknown"
            scheduled = state.get("Type") == "oneshot" and row.get("timer_active") is True and active == "inactive" and result == "success"
            journal = row.get("journal") or {}
            observed = journal.get("available") is True
            services.append({"unit": unit, "label": label, "active_state": active,
                             "status": "scheduled" if scheduled else "running" if active == "active" else "failed" if active == "failed" else active,
                             "result": result, "pid": integer(state.get("MainPID")),
                             "restarts": integer(state.get("NRestarts")), "exit_status": integer(state.get("ExecMainStatus")),
                             "journal": {"available": observed, "errors": integer(journal.get("errors")) if observed else None,
                                         "warnings": integer(journal.get("warnings")) if observed else None,
                                         "lines": integer(journal.get("lines")) if observed else None,
                                         "categories": [v for v in journal.get("categories", []) if v in ("storage_full", "permission", "timeout", "connection", "exception", "failed")] if observed else []}})
        return {"mode": "read_only", "source": "sanitized_vm_health", "available": True, "stale": False,
                "generated": stamp, "checked_at": now, "refresh_seconds": 60,
                "storage": capacity("storage"), "memory": capacity("memory"),
                "load_1m": number(data.get("load_1m")), "cpu_count": integer(data.get("cpu_count")),
                "uptime_seconds": number(data.get("uptime_seconds")),
                "journal_window_minutes": 10, "journal_line_limit_per_service": 200,
                "services": services, "execution_effect": "none"}
    except (OSError, ValueError, TypeError, AttributeError):
        return unavailable
