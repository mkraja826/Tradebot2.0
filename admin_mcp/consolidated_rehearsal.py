"""Disposable Admin release transaction rehearsal.

This module only creates its own temporary directory and in-memory test keys
are supplied by the caller. It never installs system files, invokes a service,
opens a live ledger or imports packaged executable code. The SQLite pointer
models a future atomic release selection, not the active VM release.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid

import consolidated_package as package


class Rehearsal:
    def __init__(self, public_key):
        if type(public_key) is not bytes or len(public_key) != 32:
            raise ValueError("fixture public key required")
        self._temp = tempfile.TemporaryDirectory(prefix="admin-v3-rehearsal-")
        self.root = Path(self._temp.name)
        self.public_key = public_key
        self.releases = self.root / "releases"
        self.releases.mkdir(mode=0o700)
        self.ledger = self.root / "selection.sqlite"
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE selection (id INTEGER PRIMARY KEY CHECK(id=1), commit_id TEXT NOT NULL, sequence INTEGER NOT NULL, manifest TEXT NOT NULL)")
            db.execute("CREATE TABLE receipts (request_id TEXT PRIMARY KEY, action TEXT NOT NULL, source TEXT, target TEXT NOT NULL, manifest TEXT NOT NULL)")
            db.execute("CREATE TABLE installed (commit_id TEXT PRIMARY KEY, sequence INTEGER NOT NULL, manifest TEXT NOT NULL)")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._temp.cleanup()

    def _connect(self):
        db = sqlite3.connect(self.ledger, timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        return db

    def _selected(self, db):
        return db.execute("SELECT commit_id,sequence,manifest FROM selection WHERE id=1").fetchone()

    def selected(self):
        with closing(self._connect()) as db:
            row = self._selected(db)
        return None if row is None else dict(commit=row[0], sequence=row[1], manifest_sha256=row[2])

    def _sync(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _stage(self, directory, commit, sequence):
        # Copy bounded bytes to a private directory; verify the copy rather than
        # trusting a prior observation of a mutable input directory.
        source = package._directory(directory)
        required = set(package.ARTIFACTS) | {package.ENVELOPE, package.SIGNATURE}
        if {p.name for p in source.iterdir()} != required:
            raise ValueError("signed package inventory required")
        staging = Path(tempfile.mkdtemp(prefix=".candidate-", dir=self.releases))
        try:
            for name in sorted(required):
                limit = 64 if name == package.SIGNATURE else (16384 if name == package.ENVELOPE else package.MAX_ARTIFACT)
                raw = package._read(source / name, limit)
                with (staging / name).open("xb") as output:
                    output.write(raw)
                    output.flush()
                    os.fsync(output.fileno())
            report = package.verify_signature(staging, commit, sequence, self.public_key)
            self._sync(staging)
            dest = self.releases / commit
            # The caller holds the selection ledger's exclusive write lock.
            if dest.exists() or dest.is_symlink():
                old = package.verify_signature(dest, commit, sequence, self.public_key)
                if old["manifest_sha256"] != report["manifest_sha256"]:
                    raise PermissionError("immutable revision collision")
            else:
                os.rename(staging, dest)
                self._sync(self.releases)
            return report["manifest_sha256"]
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    def _verified(self, row):
        report = package.verify_signature(self.releases / row[0], row[0], row[1], self.public_key)
        if report["manifest_sha256"] != row[2]:
            raise PermissionError("retained release manifest changed")
        return report

    def _receipt(self, request_id, action, source, target):
        return {"request_id": request_id, "action": action, "previous_commit": source,
                "selected_commit": target[0], "sequence": target[1], "manifest_sha256": target[2],
                "status": "rehearsal_committed", "environment": "disposable_fixture",
                "execution_effect": "none", "deployment_authorized": False}

    def _commit_selection(self, db, action, source, target, request_id, fail_before_commit):
        db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",
                   (request_id, action, source, target[0], target[2]))
        db.execute("INSERT INTO selection VALUES (1,?,?,?) ON CONFLICT(id) DO UPDATE SET commit_id=excluded.commit_id,sequence=excluded.sequence,manifest=excluded.manifest",
                   target)
        if fail_before_commit:
            raise RuntimeError("injected fixture interruption")
        return self._receipt(request_id, action, source, target)

    def select(self, directory, commit, sequence, *, expected_source=None, fail_before_commit=False):
        """Install a verified package in the temporary rehearsal and atomically select it."""
        commit, sequence = package._revision(commit), package._sequence(sequence)
        if expected_source is not None:
            package._revision(expected_source)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                current = self._selected(db)
                actual_source = current[0] if current else None
                if actual_source != expected_source:
                    raise PermissionError("fixture source binding mismatch")
                if current:
                    self._verified(current)
                # Rollback changes the selected release, not the highest sequence
                # ever committed. A formerly active signed package is not a new
                # upgrade merely because the selected release is older.
                high_water = db.execute("SELECT MAX(sequence) FROM installed").fetchone()[0]
                if high_water is not None and sequence <= high_water:
                    raise PermissionError("fixture sequence must advance beyond committed history")
                digest = self._stage(directory, commit, sequence)
                target = (commit, sequence, digest)
                existing = db.execute("SELECT commit_id,sequence,manifest FROM installed WHERE commit_id=?", (commit,)).fetchone()
                if existing is not None and existing != target:
                    raise PermissionError("fixture revision metadata collision")
                db.execute("INSERT OR IGNORE INTO installed VALUES (?,?,?)", target)
                result = self._commit_selection(db, "select", actual_source, target, uuid.uuid4().hex, fail_before_commit)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

    def rollback(self, target_commit, *, expected_source, fail_before_commit=False):
        """Model rollback to a previously selected, retained and reverified fixture package."""
        target_commit, expected_source = package._revision(target_commit), package._revision(expected_source)
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                current = self._selected(db)
                if current is None or current[0] != expected_source:
                    raise PermissionError("fixture rollback source mismatch")
                target = db.execute("SELECT commit_id,sequence,manifest FROM installed WHERE commit_id=?", (target_commit,)).fetchone()
                if target is None or target[1] >= current[1]:
                    raise PermissionError("previous retained release required")
                self._verified(current)
                self._verified(target)
                result = self._commit_selection(db, "rollback", expected_source, target, uuid.uuid4().hex, fail_before_commit)
                db.commit()
                return result
            except BaseException:
                db.rollback()
                raise

    def history(self):
        with closing(self._connect()) as db:
            return [dict(request_id=r[0],action=r[1],source=r[2],target=r[3],manifest_sha256=r[4])
                    for r in db.execute("SELECT request_id,action,source,target,manifest FROM receipts ORDER BY rowid")]
