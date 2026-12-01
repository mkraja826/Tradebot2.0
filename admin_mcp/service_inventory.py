"""Bounded read-only service discovery shared by the connector and CLI."""
import re
import subprocess

UNIT = re.compile(r"(?:recover-|tb2-)[A-Za-z0-9_.@-]{1,180}\.service\Z|cloudflared\.service\Z")


def inventory():
    result = subprocess.run(
        ["/usr/bin/systemctl", "list-units", "--type=service", "--all", "--plain",
         "--no-legend", "--no-pager"], capture_output=True, text=True, timeout=15,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=True)
    rows = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 4 and UNIT.fullmatch(fields[0]):
            rows.append(dict(zip(("unit", "load", "active", "sub"), fields[:4])))
        if len(rows) >= 200:
            return {"services": rows, "possibly_truncated": True}
    return {"services": rows, "possibly_truncated": False}
