"""Bootstrap-side verification shared by the MCP launcher and the release controller."""
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path("/var/lib/recover-admin-v2/control")
RELEASES = Path("/opt/recover-admin-v2/releases")
KEYS = Path("/etc/recover-admin-v2")
DOMAIN = b"recover-admin-vm-connector-v1\0"


def trusted(path):
    for entry in (*reversed(path.parents), path):
        info = entry.lstat()
        kind = stat.S_ISREG if entry == path else stat.S_ISDIR
        if info.st_uid != 0 or info.st_mode & 0o022 or not kind(info.st_mode):
            raise PermissionError(f"release input requires a protected root-owned path: {entry} (uid={info.st_uid}, mode={stat.S_IMODE(info.st_mode):04o})")
    return path


def revision(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("invalid commit")
    return value


def active():
    return revision((ROOT / "current").read_text().strip())


def installed():
    """Only an absent directory entry means uninitialized; corruption fails closed."""
    try:
        (ROOT / "current").lstat()
    except FileNotFoundError:
        return None
    return active()


def verify(commit):
    directory = RELEASES / revision(commit)
    raw = trusted(directory / "manifest.json").read_bytes()
    key = trusted(KEYS / "release.pub").read_bytes()
    signature = trusted(directory / "manifest.sig").read_bytes()
    Ed25519PublicKey.from_public_bytes(key).verify(signature, DOMAIN + raw)
    manifest = json.loads(raw)
    payload = trusted(directory / "connector.pyz")
    if (set(manifest) != {"commit", "sequence", "sha256"} or manifest["commit"] != commit
            or type(manifest["sequence"]) != int or manifest["sequence"] < 1
            or hashlib.sha256(payload.read_bytes()).hexdigest() != manifest["sha256"]):
        raise ValueError("invalid signed connector package")
    return payload, manifest["sequence"]


def launch():
    import sys
    commit = active()
    archive, _ = verify(commit)
    env = {k:v for k,v in os.environ.items() if k.startswith("TB2_ADMIN_")}
    env.update(PATH="/usr/bin:/bin", LANG="C.UTF-8", RECOVER_ADMIN_COMMIT=commit)
    os.execve(sys.executable, [sys.executable, "-I", str(archive)], env)


if __name__ == "__main__":
    launch()

