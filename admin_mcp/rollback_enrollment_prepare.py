"""Prepare an inactive two-file overlay from a signed candidate.

Does not modify unit files, the active bootstrap, policies, ledgers or pointer.
A separately reviewed host commissioning transaction must install/withdraw the
proposed override and verify the existing gateway before use.
"""
import os
import stat
import tempfile
import shutil
from pathlib import Path
import consolidated_package as package
import consolidated_staging as staging
import vm_release as release

ROOT=Path("/opt/recover-admin-v2/enrollment-overlays")
NAMES=("rollback_enrollment_overlay.py","rollback_enrollment_page.py")

def proposed_override(directory):
    return ("[Service]\nExecStart=\nExecStart=/opt/recover-admin-v2/venv/bin/python -I -B "
            +str(directory/"rollback_enrollment_overlay.py")+"\n").encode("ascii")

def prepare(commit,sequence,source,manifest_sha):
    if os.geteuid()!=0 or not os.isatty(0) or not os.isatty(1):
        raise PermissionError("independent VM console required")
    report=release.review_consolidated_candidate(commit,sequence,source)
    if report["manifest_sha256"]!=manifest_sha:
        raise PermissionError("reviewed digest mismatch")
    bundle=release.CONSOLIDATED_CANDIDATES/package._revision(commit)
    files=package.verified_bootstrap_payload(package._read(bundle/"bootstrap.tar.gz"),commit)
    root=staging._protected_directory(ROOT)
    if stat.S_IMODE(root.stat().st_mode)!=0o755:
        raise PermissionError("protected readable overlay root required")
    dest=root/commit
    if dest.exists() or dest.is_symlink():
        staging._protected_directory(dest)
        staging._runtime_permissions(dest)
        if {p.name for p in dest.iterdir()}!=set(NAMES):
            raise PermissionError("unexpected existing overlay")
        for name in NAMES:
            if package._read(dest/name)!=files[name]:
                raise PermissionError("overlay revision collision")
    else:
        temp=Path(tempfile.mkdtemp(prefix=".overlay-",dir=root))
        try:
            for name in NAMES:staging._private_write(temp/name,files[name])
            staging._runtime_permissions(temp,prepare=True)
            staging._runtime_permissions(temp)
            os.rename(temp,dest)
            staging._sync_dir(root)
        finally:
            if temp.exists():shutil.rmtree(temp)
    if release.active()!=source:
        raise PermissionError("active source changed; overlay remains inactive")
    return {"overlay_directory":str(dest),"source":source,"target":commit,
            "manifest_sha256":manifest_sha,
            "proposed_gateway_override":proposed_override(dest).decode("ascii"),
            "installed":False,"deployment_authorized":False}
