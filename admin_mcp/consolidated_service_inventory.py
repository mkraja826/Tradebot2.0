"""Fixed, read-only Admin activation dependency inventory.

External services and local overrides are not replaced by the Admin package.
An independently reviewed baseline must be bound to the eventual installation
intent. This inventory is an observation, not an approval or activation API.
"""
import hashlib
import os
from pathlib import Path
import stat

SYSTEMD = Path("/etc/systemd/system")
DROPIN_ROOTS = (Path("/etc/systemd/system"), Path("/run/systemd/system"),
                Path("/usr/lib/systemd/system"), Path("/lib/systemd/system"))
EXTERNAL = ("recover-admin-v2-approval.service", "tb2-admin-tunnel.service",
            "tb2-root-admin.service", "tb2-root-admin.socket")
PACKAGED = ("recover-admin-v2@.service", "recover-admin-v2-control@.service",
            "recover-admin-operations@.service", "recover-admin-host@.service",
            "recover-admin-v2.socket", "recover-admin-v2-control.socket",
            "recover-admin-operations.socket", "recover-admin-host.socket")


def _file_digest(path):
    from vm_release import trusted
    trusted(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or info.st_mode & 0o022 or info.st_nlink != 1
                or info.st_size > 256*1024):
            raise PermissionError("protected bounded service file required")
        raw = stream.read(256*1024+1)
    if len(raw)>256*1024:
        raise ValueError("oversized service file")
    return hashlib.sha256(raw).hexdigest()


def _dropins(name):
    """Inventory unit-specific overrides; report unsupported layouts explicitly."""
    files = {}
    seen = set()
    # /lib/systemd/system can alias /usr/lib/systemd/system.
    for base in DROPIN_ROOTS:
        directory = (base / (name+".d"))
        try:
            actual = directory.resolve(strict=True)
        except FileNotFoundError:
            continue
        if actual in seen:
            continue
        seen.add(actual)
        if directory.is_symlink() or not actual.is_dir():
            raise PermissionError("unexpected unit override directory")
        for child in sorted(actual.iterdir()):
            if not child.name.endswith(".conf"):
                continue
            if len(files)>=64:
                raise ValueError("bounded override inventory required")
            key = str(actual / child.name)
            files[key] = _file_digest(actual / child.name)
    return files


def inspect(payload=None):
    """Compare installed unit fragments against verified candidate file bytes.

    payload is the already validated bootstrap mapping, not a caller file path.
    No runtime observations, credentials, unit contents or actions are returned.
    """
    rows = []
    for name in (*EXTERNAL, *PACKAGED):
        external = name in EXTERNAL
        row = {"unit":name,"scope":"preserve_external" if external else "packaged",
               "fragment_sha256":None,"dropins":{},"candidate_matches":None}
        try:
            row["fragment_sha256"] = _file_digest(SYSTEMD/name)
            row["dropins"] = _dropins(name)
            if not external and payload is not None:
                value = payload.get("systemd/"+name)
                row["candidate_matches"] = (type(value) is bytes and
                    hashlib.sha256(value).hexdigest()==row["fragment_sha256"])
            row["status"] = "observed"
        except (OSError, ValueError, RuntimeError):
            row["status"] = "unavailable"
        rows.append(row)
    return {"units":rows,"execution_effect":"none","deployment_authorized":False,
            "limitation":"Fixed fragment and unit-specific override observation only; effective systemd resolution, independently reviewed baseline, runtime health and coordinated activation remain separate."}


def compare_baseline(observed, reviewed):
    """Exact observation comparison. An unsigned baseline is never authorization."""
    if observed.get("execution_effect")!="none" or reviewed.get("execution_effect")!="none":
        raise ValueError("read-only inventories required")
    rows=observed.get("units")
    prior=reviewed.get("units")
    if not isinstance(rows,list) or not isinstance(prior,list):
        raise ValueError("unit inventories required")
    expected=set(EXTERNAL)|set(PACKAGED)
    def index(values):
        if (len(values)!=len(expected) or any(type(row) is not dict for row in values)
                or {row.get("unit") for row in values}!=expected):
            raise ValueError("exact fixed unit inventory required")
        return {row["unit"]:row for row in values}
    left,right=index(rows),index(prior)
    changed=[]
    unavailable=[]
    for name in sorted(expected):
        a,b=left[name],right[name]
        if a.get("status")!="observed" or b.get("status")!="observed":
            unavailable.append(name)
        elif any(a.get(k)!=b.get(k) for k in ("fragment_sha256","dropins","scope")):
            changed.append(name)
    return {"unchanged":not changed and not unavailable,"changed_units":changed,
            "unavailable_units":unavailable,"deployment_authorized":False,
            "execution_effect":"none"}
