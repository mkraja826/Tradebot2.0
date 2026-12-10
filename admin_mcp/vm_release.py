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


RUNTIME_CANDIDATES = Path("/opt/recover-admin-v2/consolidated-runtime-candidates")
BOOTSTRAP = Path("/opt/recover-admin-v2/bootstrap")


def release_kind(commit):
    """A protected V3 publication is a distinct format, never a V2 fallback."""
    path = RUNTIME_CANDIDATES / revision(commit)
    try:
        path.lstat()
    except FileNotFoundError:
        return "v2"
    return "v3"


def verify_consolidated_runtime(commit):
    """Verify the V3 envelope under the existing independently pinned release key."""
    from consolidated_package import ARTIFACTS, ENVELOPE, SIGNATURE, _json, _read, verify_signature
    directory = RUNTIME_CANDIDATES / revision(commit) / "bundle"
    for name in (*ARTIFACTS, ENVELOPE, SIGNATURE):
        trusted(directory / name)
    key = trusted(KEYS / "release.pub").read_bytes()
    manifest = _json(_read(directory / ENVELOPE, 16384))
    sequence = manifest["sequence"]
    report = verify_signature(directory, commit, sequence, key)
    return directory / "connector.pyz", report


def verify_selected_backend(commit):
    """Do not launch a V3 connector with a mismatched installed backend.

    The signature binds the original bootstrap archive. Validate installed
    executable inputs against those bytes, not an unsigned revision label.
    """
    from consolidated_package import verified_bootstrap_payload, _read, _json
    # A crash between replacing the bootstrap and changing the pointer must
    # not permit a V2 connector to start against the already-installed V3 code.
    marker = _json(_read(trusted(BOOTSTRAP / "BUILD-REVISION.json"), 4096))
    if (type(marker) is not dict or set(marker) != {"commit", "source"}
            or marker["source"] != "committed_git_objects"):
        raise ValueError("invalid installed bootstrap revision marker")
    backend_commit = revision(marker["commit"])
    if release_kind(commit) != "v3":
        if release_kind(backend_commit) == "v3":
            raise PermissionError("V3 backend and V2 connector selection differ")
        return
    if backend_commit != commit:
        raise PermissionError("V3 backend and connector selection differ")
    archive, _ = verify_consolidated_runtime(commit)
    payload = verified_bootstrap_payload(_read(archive.parent / "bootstrap.tar.gz"),
                                         commit, include_inventory=True)
    for name, expected in payload.items():
        path = trusted(BOOTSTRAP / name)
        if _read(path, 4 * 1024 * 1024) != expected:
            raise PermissionError("installed V3 bootstrap differs from signed envelope")


def verify(commit):
    if release_kind(commit) == "v3":
        payload, report = verify_consolidated_runtime(commit)
        return payload, report["sequence"]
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



# Separate staging location: the current V2 launcher and controller must not
# interpret a V3 envelope as a deployable V2 connector signature.
CONSOLIDATED_CANDIDATES = Path("/opt/recover-admin-v2/consolidated-candidates")


def review_consolidated_candidate(commit, sequence, from_commit):
    """Read-only review against the active signed connector and trusted release key.

    The candidate directory is root-protected and fixed by release identity.
    This is a verification adapter, not an installer or activation entry point.
    """
    from consolidated_package import ARTIFACTS, ENVELOPE, SIGNATURE, verify_signature
    from hmac import compare_digest
    commit = revision(commit)
    from_commit = revision(from_commit)
    if type(sequence) is not int or not 1 <= sequence < 2**63:
        raise ValueError("invalid candidate sequence")
    if commit == from_commit or active() != from_commit:
        raise PermissionError("active source binding mismatch")
    _, previous_sequence = verify(from_commit)
    if sequence <= previous_sequence:
        raise PermissionError("candidate sequence must advance")
    directory = CONSOLIDATED_CANDIDATES / commit
    for name in (*ARTIFACTS, ENVELOPE, SIGNATURE):
        trusted(directory / name)
    key = trusted(KEYS / "release.pub").read_bytes()
    report = verify_signature(directory, commit, sequence, key)
    # Detect source transitions and recheck protected artifact bytes before
    # reporting the observation; the future installer must repeat verification
    # under its activation lock and independently verify installed effects.
    if active() != from_commit or verify(from_commit)[1] != previous_sequence:
        raise PermissionError("active source changed during review")
    for name in (*ARTIFACTS, ENVELOPE, SIGNATURE):
        trusted(directory / name)
    second = verify_signature(directory, commit, sequence, key)
    if not compare_digest(report["manifest_sha256"], second["manifest_sha256"]):
        raise PermissionError("candidate changed during review")
    return dict(second, previous_commit=from_commit,
                previous_sequence=previous_sequence,
                previous_signature_verified=True,
                deployment_authorized=False, execution_effect="none",
                activation_supported=False,
                limitation="Envelope verification only; installation, installed backend identity, rollback and activation integration are separate.")


def launch():
    import sys
    commit = active()
    archive, _ = verify(commit)
    verify_selected_backend(commit)
    env = {k:v for k,v in os.environ.items() if k.startswith("TB2_ADMIN_")}
    env.update(PATH="/usr/bin:/bin", LANG="C.UTF-8", RECOVER_ADMIN_COMMIT=commit)
    os.execve(sys.executable, [sys.executable, "-I", str(archive)], env)


if __name__ == "__main__":
    launch()

