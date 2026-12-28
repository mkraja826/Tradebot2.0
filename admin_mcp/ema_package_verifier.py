"""Standalone EMA package integrity verification."""
import hashlib
import json
import re
from pathlib import Path

EMA_STRATEGIES = frozenset({"ema_multitimeframe", "ema_multiframe_volumatic_v42"})

def verify_ema_package(directory, commit, digest, *, expected_strategy="ema_multitimeframe"):
    if expected_strategy not in EMA_STRATEGIES:
        raise ValueError("Invalid expected strategy")
    root = Path(directory)

    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError("Invalid commit")

    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError("Invalid manifest digest")

    # The Admin review binding covers the standalone review archive.
    # Only this exact release uses the standalone format here.
    from ema_package import COMMIT, ARCHIVE_SHA, verify_standalone
    if commit == COMMIT:
        if expected_strategy != "ema_multitimeframe":
            raise ValueError("Legacy review strategy mismatch")
        if digest != ARCHIVE_SHA:
            raise ValueError("Standalone digest mismatch")
        return verify_standalone(root)

    raw = (root / 'ema-release-manifest.json').read_bytes()

    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Manifest mismatch")

    manifest = json.loads(raw)

    expected = {
        'version': 1,
        'symbol': 'XAUTUSD',
        'environment': 'demo',
        'strategy': expected_strategy,
        'commit': commit,
        'submission_enabled': False,
        'deployment_authorized': False
    }

    for key, value in expected.items():
        if type(manifest.get(key)) is not type(value) or manifest[key] != value:
            raise ValueError("Invalid manifest: " + key)

    artifacts = manifest['artifacts']

    if set(artifacts) != {'source.tar.gz', 'runtime.tar.gz'}:
        raise ValueError("Invalid artifact inventory")

    for name, evidence in artifacts.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Invalid artifact")
        data = path.read_bytes()
        if len(data) != evidence['bytes']:
            raise ValueError("Size mismatch")
        if hashlib.sha256(data).hexdigest() != evidence['sha256']:
            raise ValueError("Artifact mismatch")

    return {
        'commit': commit,
        'integrity_verified': True,
        'signature_verified': False,
        'deployment_authorized': False,
        'execution_effect': 'none'
    }
