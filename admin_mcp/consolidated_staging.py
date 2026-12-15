"""Protected versioned Admin package staging; never switches an active release.

The host entry point requires pre-provisioned root-owned directories and the
existing trusted public key. It does not install dependencies, change policies,
write systemd units, restart services or authorize activation.
"""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shutil
import stat
import tempfile

import consolidated_package as package
import vm_release

STAGED_ROOT = Path("/opt/recover-admin-v2/consolidated-staged")
RUNTIME_ROOT = Path("/opt/recover-admin-v2/consolidated-runtime-candidates")


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _private_write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _protected_directory(path):
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or not stat.S_ISDIR(info.st_mode):
            raise PermissionError("protected staging directory required")
    return path


@contextmanager
def _lock(root):
    fd = os.open(root / ".stage.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise PermissionError("private staging lock required")
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _verify_tree(dest, commit, sequence, public_key):
    """Check the staged bundle and the exact materialized file inventory."""
    if dest.is_symlink() or not dest.is_dir() or {p.name for p in dest.iterdir()} != {"bundle", "bootstrap"}:
        raise ValueError("unexpected staged tree")
    bundle = dest / "bundle"
    report = package.verify_signature(bundle, commit, sequence, public_key)
    payload = package.verified_bootstrap_payload(package._read(bundle / "bootstrap.tar.gz"), commit, include_inventory=True)
    bootstrap = dest / "bootstrap"
    if bootstrap.is_symlink() or not bootstrap.is_dir():
        raise ValueError("invalid staged bootstrap")
    expected_dirs = {str(Path(name).parent) for name in payload} - {"."}
    observed = set()
    directories = set()
    for path in bootstrap.rglob("*"):
        name = path.relative_to(bootstrap).as_posix()
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            directories.add(name)
        elif stat.S_ISREG(info.st_mode):
            observed.add(name)
            if name not in payload or package._read(path, 4 * 1024 * 1024) != payload[name]:
                raise ValueError("staged bootstrap bytes differ")
        else:
            raise ValueError("unexpected staged member type")
    if observed != set(payload) or directories != expected_dirs:
        raise ValueError("staged bootstrap inventory differs")
    return report


def _runtime_permissions(tree, *, prepare=False):
    """The signed public-code tree is readable, never writable, by service users.

    Private staging remains private. Only a verified candidate in the separate
    runtime-candidate directory may acquire the installed-code permissions.
    """
    paths=[tree,*tree.rglob("*")]
    for path in paths:
        info=path.lstat()
        if info.st_uid!=os.geteuid() or info.st_mode&0o022:
            raise PermissionError("protected runtime candidate ownership required")
        if stat.S_ISDIR(info.st_mode):
            mode=0o755
        elif stat.S_ISREG(info.st_mode) and info.st_nlink==1:
            mode=0o644
        else:
            raise PermissionError("unexpected runtime candidate member")
        if prepare:
            os.chmod(path,mode)
        elif stat.S_IMODE(info.st_mode)!=mode:
            raise PermissionError("runtime candidate permissions differ")
    if prepare:
        for path in reversed(paths):
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)


def _stage(source, root, commit, sequence, public_key, expected_digest, *, runtime_readable=False):
    """Materialize into a dedicated staging root; also usable in disposable fixtures.

    This helper never accepts an active directory as a destination from an MCP
    argument. The host entry point fixes both roots and verifies ownership.
    """
    commit, sequence = package._revision(commit), package._sequence(sequence)
    root, source = package._directory(root), package._directory(source)
    required = set(package.ARTIFACTS) | {package.ENVELOPE, package.SIGNATURE}
    if {p.name for p in source.iterdir()} != required:
        raise ValueError("exact signed bundle required")
    with _lock(root):
        destination = root / commit
        temp = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
        try:
            bundle, bootstrap = temp / "bundle", temp / "bootstrap"
            bundle.mkdir(mode=0o700)
            bootstrap.mkdir(mode=0o700)
            for name in sorted(required):
                limit = 64 if name == package.SIGNATURE else (16384 if name == package.ENVELOPE else package.MAX_ARTIFACT)
                _private_write(bundle / name, package._read(source / name, limit))
            report = package.verify_signature(bundle, commit, sequence, public_key)
            if report["manifest_sha256"] != expected_digest:
                raise PermissionError("signed manifest does not match reviewed digest")
            files = package.verified_bootstrap_payload(package._read(bundle / "bootstrap.tar.gz"), commit, include_inventory=True)
            for name, raw in sorted(files.items()):
                target = bootstrap / name
                target.parent.mkdir(mode=0o700, exist_ok=True)
                _private_write(target, raw)
            for directory in sorted({(bootstrap / name).parent for name in files}, key=lambda p: -len(p.parts)):
                _sync_dir(directory)
            _sync_dir(bootstrap)
            _sync_dir(bundle)
            _sync_dir(temp)
            _verify_tree(temp, commit, sequence, public_key)
            if destination.exists() or destination.is_symlink():
                existing = _verify_tree(destination, commit, sequence, public_key)
                if existing["manifest_sha256"] != expected_digest:
                    raise PermissionError("immutable staged revision collision")
                if runtime_readable:
                    _runtime_permissions(destination)
                status = "already_staged_verified"
            else:
                if runtime_readable:
                    _runtime_permissions(temp,prepare=True)
                    _runtime_permissions(temp)
                os.rename(temp, destination)
                _sync_dir(root)
                status = "staged_verified"
            return dict(report, status=status, materialized_files=len(files),
                        deployment_authorized=False, execution_effect="none",
                        activation_supported=False, runtime_readable=runtime_readable)
        finally:
            if temp.exists():
                shutil.rmtree(temp)


def stage_verified_release(commit, sequence, from_commit, expected_manifest_sha256):
    """Prepare a signed candidate at a fixed protected host staging location.

    No public MCP endpoint or CLI is registered. This requires a separately
    reviewed host provisioning step; the running V2 controller is unchanged.
    """
    import re
    if os.geteuid() != 0:
        raise PermissionError("root-owned staging identity required")
    if type(expected_manifest_sha256) is not str or not re.fullmatch("[0-9a-f]{64}", expected_manifest_sha256):
        raise ValueError("exact reviewed manifest digest required")
    report = vm_release.review_consolidated_candidate(commit, sequence, from_commit)
    if report["manifest_sha256"] != expected_manifest_sha256:
        raise PermissionError("reviewed candidate binding mismatch")
    root = _protected_directory(STAGED_ROOT)
    if root.stat().st_mode & 0o077:
        raise PermissionError("private staging root required")
    key = vm_release.trusted(vm_release.KEYS / "release.pub").read_bytes()
    source = vm_release.CONSOLIDATED_CANDIDATES / package._revision(commit)
    for name in (*package.ARTIFACTS, package.ENVELOPE, package.SIGNATURE):
        vm_release.trusted(source / name)
    result = _stage(source, root, commit, sequence, key, expected_manifest_sha256)
    if vm_release.active() != from_commit:
        raise PermissionError("active release changed; staged files are not activated")
    return result


def publish_runtime_candidate(commit, sequence, from_commit, expected_manifest_sha256):
    """Materialize a verified readable candidate, without selecting or installing it.

    Fixed root only; the current bootstrap, current pointer, service units and
    authorization ledgers are not touched. This is not a V2-compatible release.
    """
    import re
    if os.geteuid()!=0:
        raise PermissionError("root publication identity required")
    if type(expected_manifest_sha256) is not str or not re.fullmatch("[0-9a-f]{64}",expected_manifest_sha256):
        raise ValueError("reviewed manifest digest required")
    report=vm_release.review_consolidated_candidate(commit,sequence,from_commit)
    if report["manifest_sha256"]!=expected_manifest_sha256:
        raise PermissionError("reviewed candidate binding mismatch")
    staging=_protected_directory(STAGED_ROOT)
    root=_protected_directory(RUNTIME_ROOT)
    if staging.stat().st_mode&0o077 or stat.S_IMODE(root.stat().st_mode)!=0o755:
        raise PermissionError("separate private staging and readable runtime roots required")
    key=vm_release.trusted(vm_release.KEYS/"release.pub").read_bytes()
    staged=staging/package._revision(commit)
    for name in (*package.ARTIFACTS,package.ENVELOPE,package.SIGNATURE):
        vm_release.trusted(staged/"bundle"/name)
    verified=_verify_tree(staged,commit,sequence,key)
    if verified["manifest_sha256"]!=expected_manifest_sha256:
        raise PermissionError("staged candidate differs from review")
    result=_stage(staged/"bundle",root,commit,sequence,key,
                  expected_manifest_sha256,runtime_readable=True)
    if vm_release.active()!=from_commit:
        raise PermissionError("active source changed; candidate remains inactive")
    return dict(result,status="runtime_candidate_prepared",deployment_authorized=False,
                activation_supported=False)
