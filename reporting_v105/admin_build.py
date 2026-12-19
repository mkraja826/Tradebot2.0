"""Render a patch for the pinned connector, retaining its original member list."""
from pathlib import Path
import hashlib
import difflib
import sys

ROOT=Path(__file__).parent
BASE="91a546bd68dbc9dc02cf3de1d8f2cdfb36c794e5"


def render(source):
    def part(name,a,b=None):
        body=(ROOT/name).read_text(encoding="utf-8")
        return body[body.index(a):body.index(b) if b else None].strip()
    # Keep the approved connector's fixed archive member set. Embed only the
    # pure snapshot reader and admin view, never a new dynamic import path.
    helper="\n\ndef _bind_gold_report(tool, manager):\n"
    body="\n\n".join([
        "from datetime import datetime, timezone\nfrom decimal import Decimal\nfrom hashlib import sha256\nfrom math import isfinite\nimport stat",
        part("capture.py","COMMIT =","ROOT ="),
        part("contract.py","SCHEMA =","def verified_history"),
        part("contract.py","def validate"),
        part("publish.py","TARGET =","def publish"),
        part("publish.py","def read(","if __name__"),
        part("analytics.py","def metrics(","def register("),
        part("admin_view.py","CHECKS ="),
        "return wrap(tool,manager)"
    ])
    helper+="\n".join("    "+line if line else "" for line in body.splitlines())+"\n\n"
    marker="def register(server, release_manager=None, operation_manager=None):"
    old="        server.tool()(registered)"
    if source.count(marker)!=1 or source.count(old)!=1:
        raise ValueError("unrecognised Admin baseline")
    return source.replace(marker,helper+marker).replace(old,
        "        if tool.__name__ in ('gold_execution_health','gold_control_status','gold_reconcile'):\n"
        "            registered = _bind_gold_report(registered, operation_manager)\n"+old)


if __name__=="__main__":
    import subprocess
    raw=subprocess.check_output(["git","show",BASE+":admin_mcp/tb2_admin.py"]).decode()
    new=render(raw)
    compile(new,"tb2_admin.py","exec")
    patch=difflib.unified_diff(raw.splitlines(True),new.splitlines(True),
        "a/admin_mcp/tb2_admin.py","b/admin_mcp/tb2_admin.py")
    Path(sys.argv[1]).write_bytes("".join(patch).encode())
    print("Admin baseline",hashlib.sha256(raw.encode()).hexdigest(),"candidate",hashlib.sha256(new.encode()).hexdigest())
