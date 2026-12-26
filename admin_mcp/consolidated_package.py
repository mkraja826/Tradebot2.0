"""Offline consolidated Admin package envelope.

Build and verify committed connector and bootstrap artifacts together. This
format does not extend the deployed V2 verifier or install anything. An envelope
is not a deployment approval, even when its integrity and signature verify.
"""
import hashlib
import json
import os
import re
import stat
import subprocess
import tarfile
import zipfile
from pathlib import Path
from build_vm_connector import build as build_connector, git_read
from build_release_package import build as build_bootstrap

DOMAIN = b"recover-admin-consolidated-v3\0"
ARTIFACTS = ("connector.pyz", "manifest.json", "bootstrap.tar.gz")
ENVELOPE = "consolidated-manifest.json"
SIGNATURE = "consolidated-manifest.sig"
MAX_ARTIFACT = 64 * 1024 * 1024
CONNECTOR_MEMBERS = frozenset({
    "__main__.py", "tb2_admin.py", "legacy_stdio.py", "admin_operation_spec.py",
    "shell_spec.py", "shell_tools.py", "service_inventory.py", "btc_v3_monitor.py",
    "build_vm_connector.py", "host_operation_spec.py",
    "build_release_package.py", "consolidated_package.py",
})
EMA_CONNECTOR_MEMBERS = CONNECTOR_MEMBERS | frozenset({'ema_runtime.py', 'ema_package.py'})

REQUIRED_BOOTSTRAP = frozenset({
    "gold_amendment_transition.py",
    "gold_control_daemon.py", "gold_reporting_session.py", "gold_trade_epoch.py", "gold_operational_provision.py",
    "gold_reporting_snapshot.py", "gold_dashboard_adapter_payload.py",
    "systemd/recover-gold-control.service", "systemd/recover-gold-control.socket",
    "vm_control.py", "vm_release.py", "vm_connector.py", "tb2_admin.py",
    "admin_operation_worker.py", "admin_operation_approval.py",
    "host_operations.py", "gold_ops_contract.py", "gold_release_registry.py", "gold_control_client.py", "gold_runtime_gate.py", "gold_control_backend.py", "gold_readonly_probe.py", "gold_readonly_adapter.py", "gold_maintenance_checkpoint.py", "gold_package_binding.py", "gold_release_switch.py", "gold_maintenance_boundary.py", "approval-requirements.lock",
    "operations.example.json", "host-operations.example.json",
    "BUILD-REVISION.json", "build_vm_connector.py",
    "gold_qa_coverage_export.py", "systemd/recover-admin-gold-qa-coverage.service",
})


# Exact previously deployed signed V3 source. Preserve its verification
# contract for rollback; every other revision retains current requirements.
PRIOR_V3_COMMIT = "ba262737712032991e04ecac6e0eb9abd34a5d63"
PRIOR_V3_REQUIRED = frozenset({
    "vm_control.py", "vm_release.py", "vm_connector.py", "tb2_admin.py",
    "admin_operation_worker.py", "admin_operation_approval.py",
    "host_operations.py", "gold_ops_contract.py", "approval-requirements.lock",
    "operations.example.json", "host-operations.example.json",
    "BUILD-REVISION.json", "build_vm_connector.py",
    "gold_qa_coverage_export.py", "systemd/recover-admin-gold-qa-coverage.service",
})

# Exact currently installed PR #153 envelope (independently observed on host).
# Preserve its original validation contract for migration/rollback. This is
# not a fallback for other commits and does not relax signature verification.
PRIOR_GOLD_ADMIN_COMMIT = "6f30a55134664fd67b37749772f4837cf5d4a6d6"
PRIOR_GOLD_ADMIN_REQUIRED = frozenset({
    "vm_control.py", "vm_release.py", "vm_connector.py", "tb2_admin.py",
    "admin_operation_worker.py", "admin_operation_approval.py", "host_operations.py",
    "gold_ops_contract.py", "gold_release_registry.py", "gold_control_client.py",
    "gold_runtime_gate.py", "gold_control_backend.py", "gold_readonly_probe.py",
    "gold_readonly_adapter.py", "gold_maintenance_checkpoint.py", "gold_package_binding.py",
    "gold_release_switch.py", "gold_maintenance_boundary.py", "approval-requirements.lock",
    "operations.example.json", "host-operations.example.json", "BUILD-REVISION.json",
    "build_vm_connector.py", "gold_qa_coverage_export.py", "systemd/recover-admin-gold-qa-coverage.service",
})


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _revision(value):
    if type(value) is not str or not re.fullmatch("[0-9a-f]{40}", value):
        raise ValueError("exact Git revision required")
    return value


def _sequence(value):
    if type(value) is not int or not 1 <= value < 2**63:
        raise ValueError("invalid sequence")
    return value


def _unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate manifest key")
        value[key] = item
    return value


def _json(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def _read(path, limit=MAX_ARTIFACT):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
            raise ValueError("bounded regular artifact required")
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized artifact")
    return raw


def _directory(path):
    path = Path(path).absolute()
    if path.resolve() != path or not path.is_dir():
        raise ValueError("canonical package directory required")
    return path


def verified_bootstrap_payload(raw, expected_commit, *, include_inventory=False):
    """Parse a bounded archive, check its complete internal inventory, and return file bytes."""
    import io
    if type(raw) is not bytes or len(raw) > MAX_ARTIFACT:
        raise ValueError("bounded bootstrap archive required")
    prefix = "recover-release-admin/"
    files = {}
    total = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for member in archive:
            if (len(files) >= 1000 or not member.isfile() or not member.name.startswith(prefix)
                    or not 0 <= member.size <= 4 * 1024 * 1024):
                raise ValueError("unsafe bootstrap member")
            name = member.name[len(prefix):]
            if (not re.fullmatch(r"(?:[A-Za-z0-9_.-]+|systemd/[A-Za-z0-9_.-]+@?\.(?:service|socket))", name)
                    or any(p in (".", "..") for p in name.split("/")) or name in files):
                raise ValueError("unsafe or duplicate bootstrap path")
            total += member.size
            if total > MAX_ARTIFACT:
                raise ValueError("bootstrap expansion exceeds limit")
            files[name] = archive.extractfile(member).read()
    if "PACKAGE-SHA256.json" not in files:
        raise ValueError("missing bootstrap inventory")
    inventory_bytes = files.pop("PACKAGE-SHA256.json")
    manifest = _json(inventory_bytes)
    if manifest != {name: _sha(data) for name, data in files.items()}:
        raise ValueError("bootstrap inventory mismatch")
    required = {PRIOR_V3_COMMIT:PRIOR_V3_REQUIRED,PRIOR_GOLD_ADMIN_COMMIT:PRIOR_GOLD_ADMIN_REQUIRED,
        '77208fedee71dfd3f52160b188ea52e8adc4a316':REQUIRED_BOOTSTRAP-{'gold_amendment_transition.py'},
        '339eda6f959c6838ac3376d61159005563d2826c':REQUIRED_BOOTSTRAP-{'gold_amendment_transition.py'}}.get(expected_commit,REQUIRED_BOOTSTRAP)
    if not required.issubset(files):
        raise ValueError("required bootstrap artifact missing")
    if _json(files["BUILD-REVISION.json"]) != {"commit": _revision(expected_commit), "source": "committed_git_objects"}:
        raise ValueError("bootstrap revision mismatch")
    if include_inventory:
        files["PACKAGE-SHA256.json"] = inventory_bytes
    return files


def verify_contents(directory, expected_commit, expected_sequence):
    """Verify both artifact inventories without extracting or importing code."""
    import io
    root = _directory(directory)
    expected_commit = _revision(expected_commit)
    expected_sequence = _sequence(expected_sequence)
    allowed = set(ARTIFACTS) | {ENVELOPE, SIGNATURE}
    names = {p.name for p in root.iterdir()}
    if not (set(ARTIFACTS) | {ENVELOPE}).issubset(names) or names - allowed:
        raise ValueError("unexpected or missing package artifact")
    raw = _read(root / ENVELOPE, 16384)
    doc = _json(raw)
    if (type(doc) is not dict or set(doc) != {"version", "commit", "sequence", "artifacts", "scope"}
            or type(doc["version"]) is not int or doc["version"] != 3
            or doc["commit"] != expected_commit or _sequence(doc["sequence"]) != expected_sequence
            or doc["scope"] != "offline_admin_candidate" or raw != _canonical(doc)
            or type(doc["artifacts"]) is not dict or set(doc["artifacts"]) != set(ARTIFACTS)):
        raise ValueError("invalid consolidated manifest")
    blobs = {}
    for name in ARTIFACTS:
        data = _read(root / name)
        if doc["artifacts"][name] != {"bytes": len(data), "sha256": _sha(data)}:
            raise ValueError("artifact digest mismatch")
        blobs[name] = data
    connector_manifest = _json(blobs["manifest.json"])
    if connector_manifest != {"commit": expected_commit, "sequence": expected_sequence,
                              "sha256": _sha(blobs["connector.pyz"])}:
        raise ValueError("connector manifest mismatch")
    with zipfile.ZipFile(io.BytesIO(blobs["connector.pyz"])) as archive:
        members = archive.infolist()
        member_names = [m.filename for m in members]
        if (len(members) > 100 or len(set(member_names)) != len(member_names)
                or frozenset(member_names) not in (CONNECTOR_MEMBERS, EMA_CONNECTOR_MEMBERS)
                or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\.py", m.filename)
                       or m.file_size > 2 * 1024 * 1024 for m in members)):
            raise ValueError("unexpected connector members")
        if archive.testzip() is not None:
            raise ValueError("connector CRC failure")
        connector_sources = {m.filename: archive.read(m) for m in members}
    files = verified_bootstrap_payload(blobs["bootstrap.tar.gz"], expected_commit)
    for name in ('ema_runtime.py', 'ema_package.py'):
        if (name in connector_sources) != (name in files):
            raise ValueError('EMA inventory mismatch: ' + name)

    for name, data in connector_sources.items():
        source_name = "vm_connector.py" if name == "__main__.py" else name
        if files.get(source_name) != data:
            raise ValueError("connector and bootstrap source differ")
    return {"commit": expected_commit, "sequence": expected_sequence,
            "manifest_sha256": _sha(raw), "artifact_count": len(blobs),
            "bootstrap_file_count": len(files), "connector_file_count": len(connector_sources),
            "integrity_verified": True, "signature_verified": False,
            "deployment_authorized": False, "execution_effect": "none"}


def build(repo, revision, sequence, destination):
    """Build unsigned candidate from one exact committed revision, never install."""
    revision, sequence = _revision(revision), _sequence(sequence)
    actual = git_read(repo, 'rev-parse', '--verify', revision+'^{commit}', text=True).strip()
    if actual != revision:
        raise ValueError("commit object mismatch")
    dest = Path(destination).absolute()
    if dest.parent.resolve() != dest.parent:
        raise ValueError("canonical destination parent required")
    build_connector(repo, revision, sequence, dest)
    build_bootstrap(dest / "bootstrap.tar.gz", repo=repo, revision=revision)
    artifacts = {}
    for name in ARTIFACTS:
        raw = _read(dest / name)
        artifacts[name] = {"bytes": len(raw), "sha256": _sha(raw)}
    doc = {"version": 3, "commit": revision, "sequence": sequence,
           "scope": "offline_admin_candidate", "artifacts": artifacts}
    with (dest / ENVELOPE).open("xb") as stream:
        stream.write(_canonical(doc))
    return verify_contents(dest, revision, sequence)


def verify_signature(directory, expected_commit, expected_sequence, public_key):
    """Offline signature check against an independently supplied trusted public key.

    This is a separate format/domain from the V2 connector manifest. Never
    substitute this signature for the current V2 activation signature.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    root = _directory(directory)
    raw = _read(root / ENVELOPE, 16384)
    signature = _read(root / SIGNATURE, 64)
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature, DOMAIN + raw)
    report = verify_contents(root, expected_commit, expected_sequence)
    if report["manifest_sha256"] != _sha(raw):
        raise ValueError("manifest changed during verification")
    return dict(report, signature_verified=True)
