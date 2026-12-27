"""Standalone EMA package integrity verification."""
import hashlib
import re
from pathlib import Path

DOMAIN = b"recover-clean-gold-ema-release-v1\x00"


def verify_inventory(directory, manifest):
    root = Path(directory)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Invalid package directory")

    raw = Path(manifest).read_bytes()
    expected = {}

    for line in raw.decode("utf-8").splitlines():
        match = re.fullmatch(
            r"([0-9a-f]{64})  ([A-Za-z0-9_./-]+)",
            line,
        )
        if not match:
            raise ValueError("Invalid inventory record")

        digest, name = match.groups()
        path = Path(name)

        if (
            path.is_absolute()
            or ".." in path.parts
            or path.as_posix() != name
            or path.parts[0] not in {
                "clean_gold", "recover_trading", "tradebot"
            }
            or name in expected
        ):
            raise ValueError("Invalid package path")

        expected[name] = digest

    actual = {}

    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Unexpected symbolic link")

        if path.is_dir():
            continue

        if not path.is_file():
            raise ValueError("Unexpected file type")

        name = path.relative_to(root).as_posix()

        if "__pycache__" in path.parts or path.suffix == ".pyc":
            raise ValueError("Generated cache file")

        actual[name] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

    if not expected or actual != expected:
        raise ValueError("Package inventory mismatch")

    return {
        "integrity_verified": True,
        "file_count": len(actual),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "signature_verified": False,
        "deployment_authorized": False,
        "execution_effect": "none",
    }


def verify_signature(
    directory,
    manifest,
    commit,
    signature,
    public_key,
):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import (
        Ed25519PublicKey,
    )

    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Invalid release commit")

    report = verify_inventory(directory, manifest)

    message = (
        DOMAIN
        + commit.encode("ascii")
        + b"\x00"
        + report["manifest_sha256"].encode("ascii")
    )

    Ed25519PublicKey.from_public_bytes(
        public_key
    ).verify(signature, message)

    return dict(
        report,
        commit_sha=commit,
        signature_verified=True,
    )

# Distinct identities for the archive used by the entry policy and the
# normalized, sorted SHA256SUMS of its unpacked files.
COMMIT = "9b0119d3bdcac87f9e8e0addabfae4b2ac472440"
ARCHIVE_SHA = "75ce0445b0f61d1742156e67d0db85902a7bffa15b65fd12befaba2ee50b7b70"
TREE_SHA = "1b7ee9e71c6493573632ae81f0993c95ea6c22e673199cf14244e2fbff7e0f94"


def tree_digest(files):
    records = "".join(f"{files[n]}  {n}\n" for n in sorted(files))
    return hashlib.sha256(records.encode()).hexdigest()


def verify_standalone(root):
    import io
    import tarfile
    from consolidated_package import _read, _directory

    root = _directory(root)
    if _read(root / "COMMIT", 41).decode().strip() != COMMIT:
        raise ValueError("Standalone revision mismatch")
    raw = _read(root / "runtime.tar.gz")
    if hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA:
        raise ValueError("Standalone archive mismatch")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
        for item in archive:
            if item.isdir():
                continue
            name = item.name.removeprefix("./")
            if not item.isfile() or name in files or ".." in Path(name).parts or Path(name).is_absolute():
                raise ValueError("Invalid runtime member")
            files[name] = hashlib.sha256(archive.extractfile(item).read()).hexdigest()
    if tree_digest(files) != TREE_SHA:
        raise ValueError("Runtime inventory mismatch")
    return dict(commit=COMMIT, manifest_sha256=ARCHIVE_SHA, inventory_sha256=TREE_SHA,
                file_count=len(files), integrity_verified=True, signature_verified=False,
                deployment_authorized=False, execution_effect="none")
