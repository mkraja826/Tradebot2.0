"""Gold maintenance checkpoint primitive.

Only a reviewed operational adapter may invoke this while holding an actual
maintenance boundary. The boundary must keep all writers excluded and the
broker flat throughout the copy. No service, order, or restoration methods.
"""
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
import time
from pathlib import Path
from contextlib import ExitStack, closing
from gold_control_client import hex_value
from gold_release_registry import protected_directory

JOURNALS=("episodes.sqlite","orders.sqlite","entry_qa.sqlite")
SOURCE=Path("/var/lib/recover-trading/gold-v2-mark-execution")
DESTINATION=Path("/var/lib/recover-gold-control/checkpoints")
CHUNK=1024*1024

def identity(p):
    s=p.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:
        raise ValueError("regular single-link journal required")
    return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_uid,s.st_mode)

def no_sidecars(root):
    for name in JOURNALS:
        for suffix in ("-wal","-shm","-journal"):
            if os.path.lexists(root/(name+suffix)):
                raise PermissionError("SQLite sidecar present")

def digest_file(p,deadline):
    h=hashlib.sha256()
    with os.fdopen(os.open(p,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f:
        for chunk in iter(lambda:f.read(CHUNK),b""):
            if time.monotonic()>deadline:raise TimeoutError("checkpoint deadline")
            h.update(chunk)
    return h.hexdigest()

def fsync_dir(p):
    fd=os.open(p,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)

def validate_source(root,owner):
    if root.resolve()!=root or not root.is_dir():raise PermissionError("canonical journal directory required")
    for name in JOURNALS:
        fields=identity(root/name)
        if fields[-2]!=owner or fields[-1]&0o022:raise PermissionError("journal ownership mismatch")
    no_sidecars(root)

def checkpoint(*,request_id,commit_sha,manifest_sha256,maintenance,account,owner,
               source=SOURCE,destination=DESTINATION,seconds=120,trust_destination=protected_directory):
    """Create a non-restoring checkpoint; publish manifest only after verification.

    maintenance is a trusted context manager yielding a callable recheck.
    Its implementation must prove quiescence and fresh flat broker state,
    not accept caller booleans. It remains an external prerequisite.
    """
    rid=hex_value(request_id,64);hex_value(commit_sha,40);hex_value(manifest_sha256,64)
    if type(owner) is not int or owner<0 or type(account) is not str or not re.fullmatch("[1-9][0-9]*",account):
        raise ValueError("Gold journal identity required")
    if not 0<seconds<=240:raise ValueError("bounded checkpoint required")
    source=Path(source);destination=Path(destination)
    if source==destination or source in destination.parents or destination in source.parents:
        raise ValueError("separate checkpoint storage required")
    trust_destination(destination)
    deadline=time.monotonic()+seconds
    with maintenance() as recheck, ExitStack() as stack:
        if recheck() is not True:raise PermissionError("maintenance state unverified")
        validate_source(source,owner)
        before={name:identity(source/name) for name in JOURNALS}
        if os.statvfs(destination).f_bavail*os.statvfs(destination).f_frsize < sum(v[2] for v in before.values())+64*1024*1024:
            raise OSError("insufficient checkpoint space")
        # Pin all three read transactions in DELETE mode. A writer attempting
        # to commit during the snapshot must wait; external exclusion is
        # still needed to prevent logically torn cross-database state.
        for name in JOURNALS:
            db=stack.enter_context(closing(sqlite3.connect((source/name).as_uri()+"?mode=ro",uri=True,timeout=1)))
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA journal_mode").fetchone()!=("delete",):
                raise PermissionError("unsupported journal mode")
            db.execute("BEGIN")
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            if name!="entry_qa.sqlite":
                if db.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchall()!=[(account,)]:
                    raise PermissionError("journal account mismatch")
        no_sidecars(source)
        if recheck() is not True or before!={name:identity(source/name) for name in JOURNALS}:
            raise PermissionError("maintenance state changed")
        final=destination/rid
        if os.path.lexists(final):raise FileExistsError("checkpoint already exists")
        # Own only this unpublished directory. After rename, cleanup is a no-op.
        staging=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".incomplete-",dir=destination)));staging.chmod(0o700)
        records=[]
        for name in JOURNALS:
            inp=source/name;out=staging/name
            h=hashlib.sha256();size=0
            with os.fdopen(os.open(inp,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f,os.fdopen(os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as g:
                for chunk in iter(lambda:f.read(CHUNK),b""):
                    if time.monotonic()>deadline:raise TimeoutError("checkpoint deadline")
                    h.update(chunk);g.write(chunk);size+=len(chunk)
                g.flush();os.fsync(g.fileno())
            if size!=before[name][2] or digest_file(out,deadline)!=h.hexdigest():raise ValueError("checkpoint copy mismatch")
            with closing(sqlite3.connect(out.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=1)) as db:
                db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
                if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("checkpoint integrity failure")
            records.append(dict(file=name,bytes=size,sha256=h.hexdigest()))
        validate_source(source,owner)
        if before!={name:identity(source/name) for name in JOURNALS}:raise PermissionError("source identity changed")
        for r in records:
            if digest_file(source/r["file"],deadline)!=r["sha256"]:raise PermissionError("source content changed")
        if time.monotonic()>deadline or recheck() is not True:raise PermissionError("final maintenance check failed")
        no_sidecars(source)
        manifest=dict(version=1,symbol="XAUTUSD",environment="demo",request_id=rid,
                      commit_sha=commit_sha,manifest_sha256=manifest_sha256,files=records,
                      source_unchanged=True,integrity_verified=True,logical_cross_database_consistency_verified=False,
                      restoration_authorized=False,deployment_authorized=False)
        raw=json.dumps(manifest,sort_keys=True,separators=(",",":")).encode()
        with os.fdopen(os.open(staging/"manifest.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        fsync_dir(staging)
        # The protected destination and one-shot backend claim serialize publication.
        if os.path.lexists(final):raise FileExistsError("checkpoint already exists")
        os.rename(staging,final);fsync_dir(destination)
        return dict(checkpoint_id=rid,checkpoint_manifest_sha256=hashlib.sha256(raw).hexdigest(),
                    files=len(records),integrity_verified=True,logical_cross_database_consistency_verified=False,
                    restoration_authorized=False,deployment_authorized=False)
