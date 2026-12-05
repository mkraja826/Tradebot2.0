#!/usr/bin/env python3
"""Fixed read-only VM probes; publish no credentials, arguments or raw logs."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

UNITS = (
    "recover-btc-v3-demo.service", "recover-gold-v2-mark-demo.service",
    "recover-gold-v2-mark-hybrid.service", "nexustrade-dashboard.service",
    "recover-chart-feed.service", "recover-dashboard-current-export.service",
    "recover-dashboard-wallet-export.service", "tb2-gold-qa-export.service",
)
CATEGORIES = {"storage_full": r"no space left|disk full", "permission": r"permission denied|access denied",
              "timeout": r"timed? ?out|timeout", "connection": r"connection refused|connection reset",
              "exception": r"traceback|exception", "failed": r"\bfailed\b"}

def run(args):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=5, check=False)
        return p.stdout if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None

def summarize_journal(raw):
    if raw is None:
        return {"available": False, "errors": None, "warnings": None, "categories": [], "lines": 0}
    errors = warnings = lines = 0
    categories = set()
    for line in raw.splitlines()[:200]:
        try:
            row = json.loads(line)
            priority = int(row.get("PRIORITY", 6))
            message = row.get("MESSAGE", "")
            if not isinstance(message, str):
                message = ""
            lines += 1
            matched = {k for k, pattern in CATEGORIES.items() if re.search(pattern, message[:12000], re.I)}
            if priority <= 3 or matched:
                errors += 1
                categories.update(matched)
            elif priority == 4:
                warnings += 1
        except (ValueError, TypeError, AttributeError):
            continue
    return {"available": True, "errors": errors, "warnings": warnings,
            "categories": sorted(categories), "lines": lines}

def snapshot():
    storage = os.statvfs("/")
    total, free = storage.f_blocks * storage.f_frsize, storage.f_bavail * storage.f_frsize
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        k, _, v = line.partition(":")
        if k in ("MemTotal", "MemAvailable"):
            memory[k] = int(v.split()[0]) * 1024
    services = []
    fields = "LoadState,ActiveState,SubState,Type,Result,MainPID,NRestarts,ExecMainStatus"
    for unit in UNITS:
        raw = run(["systemctl", "show", unit, "--no-pager", "--property=" + fields])
        state = dict(line.split("=", 1) for line in (raw or "").splitlines() if "=" in line)
        timer = run(["systemctl", "show", unit.replace(".service", ".timer"), "--value", "--property=ActiveState"])
        journal = run(["journalctl", "--unit=" + unit, "--since=-10min", "--lines=200", "--output=json", "--no-pager"])
        services.append({"unit": unit, "state": state, "timer_active": (timer or "").strip() == "active",
                         "journal": summarize_journal(journal)})
    return {"generated": time.time(), "execution_effect": "none", "source": "sanitized_vm_health",
            "storage": {"total_bytes": total, "available_bytes": free},
            "memory": {"total_bytes": memory.get("MemTotal"), "available_bytes": memory.get("MemAvailable")},
            "load_1m": os.getloadavg()[0], "cpu_count": os.cpu_count(),
            "uptime_seconds": float(Path("/proc/uptime").read_text().split()[0]),
            "journal_window_minutes": 10, "journal_line_limit_per_service": 200, "services": services}

def main():
    directory = Path("/var/lib/recover-dashboard-current")
    report = snapshot()
    fd, name = tempfile.mkstemp(prefix=".health-", dir=directory)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(report, stream, allow_nan=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
            os.fchmod(stream.fileno(), 0o640)
        import grp
        os.chown(name, 0, grp.getgrnam("recovertrading").gr_gid)
        os.replace(name, directory / "health.json")
    finally:
        if os.path.exists(name):
            os.unlink(name)
    print("sanitized_health_snapshot_published")

if __name__ == "__main__":
    main()
