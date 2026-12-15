"""Verify retained V2 recovery code before a future consolidated migration.

This is a read-only verification contract. It does not select releases,
consume approvals, alter service units, restore files or execute package code.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from consolidated_package import _json, _read, _sha, _revision, _sequence
import consolidated_package as package
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

V2_DOMAIN=b"recover-admin-vm-connector-v1\0"
MAX_TOTAL=64*1024*1024
CONNECTOR_FILES={"connector/connector.pyz","connector/manifest.json","connector/manifest.sig"}
V3_FILES={"connector/"+n for n in (*package.ARTIFACTS,package.ENVELOPE,package.SIGNATURE)}


def verify_snapshot(root, expected_commit, expected_digest, release_key):
    """Verify exact saved inventory, connector signature and recorded drift.

    Ownership and ancestry are separately checked by the fixed host caller.
    No path in the recovery manifest is used before validating its syntax.
    """
    root=Path(root)
    if root.resolve()!=root or not root.is_dir():
        raise PermissionError("canonical recovery directory required")
    expected_commit=_revision(expected_commit)
    if type(expected_digest) is not str or not re.fullmatch("[0-9a-f]{64}",expected_digest):
        raise ValueError("reviewed recovery inventory digest required")
    raw=_read(root/"RECOVERY-INVENTORY.json",256*1024)
    if _sha(raw)!=expected_digest:
        raise PermissionError("recovery inventory digest mismatch")
    doc=_json(raw)
    if (type(doc) is not dict or set(doc)!={"active_commit","active_sequence","files","bootstrap_drift","scope"}
            or doc["active_commit"]!=expected_commit
            or doc["scope"]!="installed_code_only_no_policies_or_ledgers"):
        raise ValueError("unexpected recovery inventory")
    seq=_sequence(doc["active_sequence"])
    entries=doc["files"]
    if type(entries) is not dict or not 4<=len(entries)<=1006:
        raise ValueError("bounded recovery inventory required")
    connector_names={n for n in entries if n.startswith("connector/")}
    if connector_names not in (CONNECTOR_FILES,V3_FILES):
        raise ValueError("exact V2 or V3 recovery connector inventory required")
    v3=connector_names==V3_FILES
    files={}
    total=0
    for name,digest in entries.items():
        if (name not in connector_names and not re.fullmatch(
                r"bootstrap/(?:[A-Za-z0-9_.-]+|systemd/[A-Za-z0-9_.-]+@?\.(?:service|socket))",name)
                or any(part in (".","..") for part in name.split("/"))
                or type(digest) is not str or not re.fullmatch("[0-9a-f]{64}",digest)):
            raise ValueError("invalid recovery member")
        p=root/name
        if p.resolve()!=p:
            raise PermissionError("unexpected recovery symlink")
        data=_read(p,MAX_TOTAL if name in connector_names else 4*1024*1024)
        total+=len(data)
        if total>MAX_TOTAL or _sha(data)!=digest:
            raise ValueError("recovery artifact digest mismatch")
        files[name]=data
    expected=set(entries)|{"RECOVERY-INVENTORY.json"}
    actual=set()
    dirs=set()
    for p in root.rglob("*"):
        name=p.relative_to(root).as_posix()
        s=p.lstat()
        if stat.S_ISREG(s.st_mode):
            actual.add(name)
        elif stat.S_ISDIR(s.st_mode):
            dirs.add(name)
        else:
            raise PermissionError("unexpected recovery member type")
    parents={str(Path(n).parent) for n in expected}-{"."}
    parents|={str(p) for n in tuple(parents) for p in Path(n).parents if str(p)!="."}
    if actual!=expected or dirs!=parents:
        raise ValueError("recovery tree differs from inventory")
    if v3:
        report=package.verify_signature(root/"connector",expected_commit,seq,release_key)
        envelope=files["connector/"+package.ENVELOPE]
        if report["manifest_sha256"]!=_sha(envelope):
            raise PermissionError("recovery envelope changed")
        payload=package.verified_bootstrap_payload(files["connector/bootstrap.tar.gz"],expected_commit,include_inventory=True)
        saved={n[len("bootstrap/"):]:b for n,b in files.items() if n.startswith("bootstrap/")}
        if saved!=payload or doc["bootstrap_drift"]!=[]:
            raise PermissionError("V3 recovery bootstrap must match signed source exactly")
    else:
        connector=files["connector/manifest.json"]
        Ed25519PublicKey.from_public_bytes(release_key).verify(files["connector/manifest.sig"],V2_DOMAIN+connector)
        if _json(connector)!={"commit":expected_commit,"sequence":seq,"sha256":_sha(files["connector/connector.pyz"])}:
            raise ValueError("recovery signed connector binding mismatch")
    inventory=_json(files["bootstrap/PACKAGE-SHA256.json"])
    if type(inventory) is not dict or set(entries)-connector_names-{"bootstrap/PACKAGE-SHA256.json"}!={"bootstrap/"+n for n in inventory}:
        raise ValueError("recovery bootstrap inventory mismatch")
    drift=sorted(n for n,h in inventory.items() if _sha(files["bootstrap/"+n])!=h)
    if doc["bootstrap_drift"]!=drift:
        raise ValueError("recorded bootstrap drift differs")
    return {"status":"recovery_snapshot_verified","active_commit":expected_commit,
            "active_sequence":seq,"inventory_sha256":expected_digest,
            "file_count":len(entries),"bootstrap_drift":drift,
            "signed_connector_verified":True,"bootstrap_signature_verified":v3,
            "configuration_and_ledgers_included":False,"rollback_commissioned":False,
            "deployment_authorized":False,"execution_effect":"none"}
