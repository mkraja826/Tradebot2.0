"""Read-only systemd discovery for the Admin V3 diagnostic interface."""
import re
import subprocess

UNIT = re.compile(r"[A-Za-z0-9_.@:\\-]{1,255}\.service\Z")
SYSTEMCTL = "/usr/bin/systemctl"

def inventory():
    result = subprocess.run(
        [SYSTEMCTL, "list-units", "--type=service", "--all", "--plain",
         "--no-legend", "--no-pager"],
        capture_output=True, text=True, timeout=15, check=True,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    )
    rows = []
    for line in result.stdout.splitlines():
        fields = line.split(None, 4)
        if len(fields) >= 4 and UNIT.fullmatch(fields[0]):
            rows.append(dict(zip(("unit", "load", "active", "sub"), fields[:4])))
        if len(rows) >= 500:
            return {"services": rows, "possibly_truncated": True}
    return {"services": rows, "possibly_truncated": False}

def status(unit):
    if not isinstance(unit, str) or not UNIT.fullmatch(unit) or unit.startswith("-"):
        raise ValueError("Invalid service name")
    result = subprocess.run(
        [SYSTEMCTL, "show", "--property=LoadState,ActiveState,SubState,MainPID,NRestarts", "--", unit],
        capture_output=True, text=True, timeout=10, check=True,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
    )
    allowed = {"LoadState", "ActiveState", "SubState", "MainPID", "NRestarts"}
    return {k: v for line in result.stdout.splitlines()
            for k, sep, v in [line.partition("=")] if sep and k in allowed}
