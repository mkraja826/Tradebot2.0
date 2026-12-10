"""Disposable checkpoint rehearsal only. No live journal access or restore."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import tempfile
from contextlib import closing

JOURNALS=("episodes.sqlite","orders.sqlite","entry_qa.sqlite")

def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

def rehearse(root,*,seconds=10):
    # This module is intentionally confined to caller-created fixture directories.
    root=Path(root).resolve(strict=True)
    if root.parent!=Path("/tmp") or not root.name.startswith("gold-checkpoint-fixture-"):
        raise ValueError("disposable fixture required")
    if not 0<seconds<=30:raise ValueError("bounded rehearsal required")
    src=root/"source"
    if src.is_symlink() or not src.is_dir():raise ValueError("invalid fixture source")
    if set(p.name for p in src.iterdir())!=set(JOURNALS):raise ValueError("fixture inventory mismatch")
    paths=[src/name for name in JOURNALS]
    if any(p.is_symlink() or not p.is_file() or p.stat().st_nlink!=1 for p in paths):raise ValueError("invalid fixture file")
    before={p.name:sha(p) for p in paths}
    dest=Path(tempfile.mkdtemp(prefix="checkpoint-",dir=root));dest.chmod(0o700)
    deadline=time.monotonic()+seconds
    def progress(status,remaining,total):
        if time.monotonic()>deadline:raise TimeoutError("checkpoint rehearsal deadline")
    items=[]
    for p in paths:
        target=dest/p.name
        with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=1)) as source, closing(sqlite3.connect(target)) as copy:
            source.execute("PRAGMA query_only=ON")
            source.backup(copy,pages=128,progress=progress,sleep=.01)
            if copy.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("checkpoint integrity failure")
        target.chmod(0o600)
        items.append({"file":p.name,"bytes":target.stat().st_size,"sha256":sha(target)})
    if before!={p.name:sha(p) for p in paths}:raise ValueError("fixture changed during backup")
    manifest={"scope":"disposable_fixture_only","files":items,"source_unchanged":True,
              "cross_database_atomicity_proven":False,"deployment_authorized":False,"restoration_authorized":False}
    p=dest/"manifest.json"
    p.write_text(json.dumps(manifest,sort_keys=True));p.chmod(0o600)
    return dest,manifest
