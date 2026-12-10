"""Version-pinned rollback signer launcher and offline preparation.

The signer runtime is independent of the active Admin bootstrap. Preparation
does not start a service, authorize rollback, change group membership, or
modify either credential ledger. Only the existing signer identity runs it.
"""
import os
import pwd
import stat
import sys
from pathlib import Path

ROOT=Path("/opt/recover-admin-v2/rollback-signer-candidates")
KEYS=Path("/etc/recover-admin-v2")

def pin_tree(tree):
    # No candidate member may be mutable by a service user or linked elsewhere.
    for path in (*reversed(tree.parents),tree,*tree.rglob("*")):
        st=path.lstat()
        if st.st_uid!=0 or st.st_mode&0o022:
            raise PermissionError("protected independent signer tree required")
        if stat.S_ISDIR(st.st_mode):
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:
            raise PermissionError("unexpected signer runtime member")

def runtime_path(commit):
    import re
    if type(commit) is not str or not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("exact signer revision required")
    return ROOT/commit

def render_unit(template,commit):
    """Render exactly one fixed service, never install an open-ended template."""
    runtime_path(commit)
    if type(template) is not bytes or len(template)>16384:
        raise ValueError("bounded signed unit template required")
    text=template.decode("ascii")
    if text.count("%i")!=3 or "\nConflicts=recover-rollback.service\n" not in text:
        raise ValueError("unexpected signer unit template")
    text=text.replace("\nConflicts=recover-rollback.service\n","\n").replace("%i",commit)
    if "%" in text:
        raise ValueError("unexpected unit specifier")
    return text

def prepare(commit,sequence,source,manifest_sha):
    """Materialize signed code in a distinct root; report commissioning inputs."""
    if os.geteuid()!=0 or not os.isatty(0) or not os.isatty(1):
        raise PermissionError("independent VM console required")
    import vm_release as release
    import consolidated_package as package
    import consolidated_staging as staging
    dest=runtime_path(commit)
    report=release.review_consolidated_candidate(commit,sequence,source)
    if report["manifest_sha256"]!=manifest_sha:
        raise PermissionError("reviewed manifest mismatch")
    root=staging._protected_directory(ROOT)
    if stat.S_IMODE(root.stat().st_mode)!=0o755:
        raise PermissionError("protected readable signer root required")
    bundle=release.CONSOLIDATED_CANDIDATES/package._revision(commit)
    key=release.trusted(KEYS/"release.pub").read_bytes()
    result=staging._stage(bundle,root,commit,sequence,key,manifest_sha,runtime_readable=True)
    pin_tree(dest)
    staging._verify_tree(dest,commit,sequence,key)
    if release.active()!=source:
        raise PermissionError("active source changed; signer remains inactive")
    template=package._read(dest/"bootstrap"/"systemd"/"recover-rollback@.service",16384)
    unit=render_unit(template,commit)
    return dict(result,signer_directory=str(dest),unit="recover-rollback.service",
                proposed_unit=unit,installed=False,started=False,rollback_authorized=False)

def main():
    signer=pwd.getpwnam("recover-rollback")
    approval=pwd.getpwnam("recover-approval")
    if signer.pw_uid in (0,approval.pw_uid) or os.geteuid()!=signer.pw_uid:
        raise PermissionError("existing isolated signer identity required")
    local=Path(__file__).resolve().parent
    tree=runtime_path(local.parent.name)
    if local!=tree/"bootstrap":
        raise PermissionError("versioned signer tree required")
    pin_tree(tree)
    sys.path.insert(0,str(local))
    import consolidated_package as package
    from consolidated_staging import _verify_tree
    from vm_release import trusted
    key=trusted(KEYS/"release.pub").read_bytes()
    raw=package._read(tree/"bundle"/package.ENVELOPE,16384)
    manifest=package._json(raw)
    _verify_tree(tree,tree.name,manifest["sequence"],key)
    # Confirm the existing isolated private key matches the pinned independent
    # public key; never print, copy, rotate or generate either key.
    from approval_rollback_service import protected_read, main as serve
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    private=protected_read(Path("/var/lib/recover-rollback/signing.key"),signer.pw_uid,0o600,32)
    pinned=trusted(KEYS/"rollback.pub").read_bytes()
    derived=Ed25519PrivateKey.from_private_bytes(private).public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
    if derived!=pinned or pinned==key:
        raise PermissionError("independent rollback key pin mismatch")
    del private
    serve()

if __name__=="__main__":main()
