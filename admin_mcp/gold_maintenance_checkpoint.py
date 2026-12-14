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
from contextlib import ExitStack, closing, contextmanager
from gold_control_client import hex_value
from gold_release_registry import protected_directory

JOURNALS=("episodes.sqlite","orders.sqlite","entry_qa.sqlite")
SOURCE=Path("/var/lib/recover-trading/gold-v2-mark-execution")
DESTINATION=Path("/var/lib/recover-gold-control/checkpoints")
CHUNK=1024*1024
V23_SOURCE=Path("/var/lib/recover-trading/gold-v23-execution")
V23_JOURNALS=("v23-execution-operational.sqlite","settings.sqlite","v23-tape-operational.sqlite","v23-learning-operational.sqlite")

def checkpoint_paths(source,v23_source=None):
    files={name:Path(source)/name for name in JOURNALS}
    if v23_source is not None:
        files.update({name:Path(v23_source)/name for name in V23_JOURNALS})
    return files

def validate_v23_source(root,owner):
    root=Path(root);s=root.lstat()
    if (root.resolve()!=root or not stat.S_ISDIR(s.st_mode) or s.st_uid!=owner
            or stat.S_IMODE(s.st_mode)!=0o700):
        raise PermissionError("private V2.3 namespace required")
    for name in V23_JOURNALS:
        fields=identity(root/name)
        if fields[-2]!=owner or stat.S_IMODE(fields[-1])!=0o600:
            raise PermissionError("private V2.3 journal required")
        for suffix in ("-wal","-shm","-journal"):
            if os.path.lexists(root/(name+suffix)):
                raise PermissionError("V2.3 SQLite sidecar present")

def v23_scope_check(db,name,account,product_id):
    if type(product_id) is not int or product_id<=0:
        raise ValueError("exact demo product required")
    scope=json.dumps(dict(account_id=account,product_id=product_id,
        environment="delta_india_demo",symbol="XAUTUSD"),sort_keys=True,separators=(",",":"))
    if name==V23_JOURNALS[0]:
        app=0x47532833;query="SELECT scope FROM state WHERE id=1";wanted=[(scope,)]
    elif name==V23_JOURNALS[1]:
        app=0x47562319;query="SELECT account,environment,symbol FROM head WHERE id=1"
        wanted=[(account,"delta_india_demo","XAUTUSD")]
        if db.execute("PRAGMA user_version").fetchone()!=(1,):
            raise PermissionError("unsupported V2.3 settings schema")
    elif name==V23_JOURNALS[2]:
        app=0x47532354;query="SELECT value FROM scope";wanted=[(scope,)]
    elif name==V23_JOURNALS[3]:
        app=0x47563233;query="SELECT account,environment,symbol FROM scope WHERE id=1"
        wanted=[(account,"delta_india_demo","XAUTUSD")]
        if db.execute("PRAGMA user_version").fetchone()!=(1,):
            raise PermissionError("unsupported V2.3 learning schema")
    else:raise ValueError("unknown V2.3 journal")
    if db.execute("PRAGMA application_id").fetchone()!=(app,) or db.execute(query).fetchall()!=wanted:
        raise PermissionError("V2.3 journal scope mismatch")

@contextmanager
def measured(profile, stage):
    started=time.monotonic()
    try:yield
    finally:
        if profile is not None:
            profile[stage]=profile.get(stage,0.0)+time.monotonic()-started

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
               source=SOURCE,destination=DESTINATION,seconds=240,trust_destination=protected_directory,profile=None,
               v23_source=None,product_id=None):
    """Create a non-restoring checkpoint; publish manifest only after verification.

    maintenance is a trusted context manager yielding a callable recheck.
    Its implementation must prove quiescence and fresh flat broker state,
    not accept caller booleans. It remains an external prerequisite.
    """
    rid=hex_value(request_id,64);hex_value(commit_sha,40);hex_value(manifest_sha256,64)
    if profile is not None and type(profile) is not dict:raise ValueError("profile dictionary required")
    if type(owner) is not int or owner<0 or type(account) is not str or not re.fullmatch("[1-9][0-9]*",account):
        raise ValueError("Gold journal identity required")
    if not 0<seconds<=240:raise ValueError("bounded checkpoint required")
    source=Path(source);destination=Path(destination)
    if source==destination or source in destination.parents or destination in source.parents:
        raise ValueError("separate checkpoint storage required")
    if (v23_source is None)!=(product_id is None):
        raise ValueError("complete V2.3 checkpoint scope required")
    if v23_source is not None:
        v23_source=Path(v23_source)
        if (v23_source==source or v23_source==destination or
            v23_source in destination.parents or destination in v23_source.parents):
            raise ValueError("separate V2.3 checkpoint storage required")
    paths=checkpoint_paths(source,v23_source)
    def validate_all():
        validate_source(source,owner)
        if v23_source is not None:validate_v23_source(v23_source,owner)
    def identities():return {name:identity(path) for name,path in paths.items()}
    trust_destination(destination)
    with maintenance() as recheck, ExitStack() as stack:
        if recheck() is not True:raise PermissionError("maintenance state unverified")
        validate_all()
        before=identities()
        if os.statvfs(destination).f_bavail*os.statvfs(destination).f_frsize < sum(v[2] for v in before.values())+64*1024*1024:
            raise OSError("insufficient checkpoint space")
        # Pin all journal read transactions in DELETE mode. A writer attempting
        # to commit during the snapshot must wait; external exclusion is
        # still needed to prevent logically torn cross-database state.
        for name,path in paths.items():
            db=stack.enter_context(closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=1)))
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA journal_mode").fetchone()!=("delete",):
                raise PermissionError("unsupported journal mode")
            db.execute("BEGIN")
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
            if name in V23_JOURNALS:
                v23_scope_check(db,name,account,product_id)
            elif name!="entry_qa.sqlite":
                if db.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchall()!=[(account,)]:
                    raise PermissionError("journal account mismatch")
        validate_all()
        if recheck() is not True or before!=identities():
            raise PermissionError("maintenance state changed")
        final=destination/rid
        if os.path.lexists(final):raise FileExistsError("checkpoint already exists")
        # The bounded copy/verification budget begins after authenticated
        # maintenance acquisition and preflight. Those are bounded by the
        # enclosing operational transport, not charged twice to the I/O limit.
        deadline=time.monotonic()+seconds
        # Own only this unpublished directory. After rename, cleanup is a no-op.
        staging=Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".incomplete-",dir=destination)));staging.chmod(0o700)
        records=[]
        for name,inp in paths.items():
            out=staging/name
            h=hashlib.sha256();size=0
            with os.fdopen(os.open(inp,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f,os.fdopen(os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as g:
                while True:
                    with measured(profile,"copy_read_seconds"):chunk=f.read(CHUNK)
                    if not chunk:break
                    if time.monotonic()>deadline:raise TimeoutError("checkpoint deadline")
                    with measured(profile,"copy_hash_seconds"):h.update(chunk)
                    with measured(profile,"copy_write_seconds"):g.write(chunk)
                    size+=len(chunk)
                with measured(profile,"fsync_seconds"):
                    g.flush();os.fsync(g.fileno())
            with measured(profile,"destination_hash_seconds"):
                if size!=before[name][2] or digest_file(out,deadline)!=h.hexdigest():raise ValueError("checkpoint copy mismatch")
            with closing(sqlite3.connect(out.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=1)) as db:
                db.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
                with measured(profile,"sqlite_integrity_seconds"):
                    if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("checkpoint integrity failure")
            records.append(dict(file=name,bytes=size,sha256=h.hexdigest()))
        # The held maintenance boundary excludes all writers and the pinned
        # SQLite read transactions also prevent ordinary DELETE-mode commits.
        # Each source was hashed during copying, and the durable destination
        # was independently re-read and hashed. Re-reading every source again
        # adds no evidence under that exclusion contract. Retain inode, size,
        # nanosecond mtime AND ctime checks so a write followed by restored
        # mtime is still rejected; the final maintenance recheck remains held.
        with measured(profile,"source_identity_seconds"):
            validate_all()
            if before!=identities():raise PermissionError("source identity changed")
        final_check=getattr(recheck,'fresh',recheck)
        if time.monotonic()>deadline or final_check() is not True or time.monotonic()>deadline:
            raise PermissionError("final maintenance check failed")
        validate_all()
        if before!=identities():raise PermissionError("source identity changed at final check")
        manifest=dict(version=2 if v23_source is not None else 1,symbol="XAUTUSD",environment="demo",request_id=rid,
                      commit_sha=commit_sha,manifest_sha256=manifest_sha256,files=records,
                      source_identity=before,
                      checkpoint_identity={n:identity(staging/n) for n in paths},
                      source_unchanged=True,integrity_verified=True,logical_cross_database_consistency_verified=False,
                      restoration_authorized=False,deployment_authorized=False)
        if v23_source is not None:
            manifest["v23_scope_sha256"]=hashlib.sha256(json.dumps(
                dict(account_id=account,product_id=product_id,environment="delta_india_demo",symbol="XAUTUSD"),
                sort_keys=True,separators=(",",":")).encode()).hexdigest()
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


V23_PREDECESSOR_EXTRA={
    "strategy_policy":("strategy-policy.sqlite",True),
    "reporting_session":(Path("/var/lib/recover-gold-control/reporting-session.json"),False),
    "gold_configuration":(Path("/etc/recover-trading/gold-v2-demo.env"),False),
    "gold_selector":(Path("/etc/systemd/system/recover-gold-v2-mark-demo.service.d/zzzzzz-recover-gold-project.conf"),False),
}


def checkpoint_v23_predecessor(*,request_id,commit_sha,manifest_sha256,maintenance,account,owner,
        source=SOURCE,destination=DESTINATION,seconds=240,trust_destination=protected_directory):
    """Extend the existing checkpoint under its SAME held maintenance boundary.

    The extra backup is private on-host state, never part of the signing packet.
    This copies history/settings/configuration and never restores or migrates
    an execution journal. The original checkpoint's logical-consistency limit
    remains explicit. No services, approvals or credentials are returned.
    """
    rid=hex_value(request_id,64);source=Path(source);destination=Path(destination)
    with maintenance() as recheck,ExitStack() as stack:
        if recheck() is not True:raise PermissionError("maintenance state unverified")
        entries={label:((source/path) if isinstance(path,str) else Path(path),database)
            for label,(path,database) in V23_PREDECESSOR_EXTRA.items()}
        before={label:identity(path) for label,(path,_) in entries.items()}
        for label,(path,database) in entries.items():
            info=path.lstat()
            if path.is_symlink() or info.st_mode&0o022:raise PermissionError("protected predecessor metadata required")
            if database:
                for suffix in ("-wal","-shm","-journal"):
                    if os.path.lexists(str(path)+suffix):raise PermissionError("policy SQLite sidecar present")
                db=stack.enter_context(closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=1)))
                db.execute("PRAGMA query_only=ON")
                if db.execute("PRAGMA journal_mode").fetchone()!=("delete",):raise PermissionError("quiescent policy required")
                db.execute("BEGIN");db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        @contextmanager
        def held():yield recheck
        core=checkpoint(request_id=rid,commit_sha=commit_sha,manifest_sha256=manifest_sha256,
            maintenance=held,account=account,owner=owner,source=source,destination=destination,
            seconds=seconds,trust_destination=trust_destination)
        root=destination/rid;extra=root/'ancillary';extra.mkdir(mode=0o700)
        deadline=time.monotonic()+seconds;records=[]
        for label,(path,database) in entries.items():
            out=extra/label;h=hashlib.sha256();size=0
            with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as f,os.fdopen(os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as g:
                while True:
                    chunk=f.read(CHUNK)
                    if not chunk:break
                    if time.monotonic()>deadline:raise TimeoutError("ancillary checkpoint deadline")
                    h.update(chunk);g.write(chunk);size+=len(chunk)
                g.flush();os.fsync(g.fileno())
            if size!=before[label][2] or digest_file(out,deadline)!=h.hexdigest():raise ValueError("ancillary copy mismatch")
            if database:
                with closing(sqlite3.connect(out.absolute().as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
                    if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise ValueError("policy backup integrity failure")
            records.append(dict(label=label,source_path=str(path),bytes=size,sha256=h.hexdigest(),
                source_identity=before[label],backup_identity=identity(out)))
        if before!={label:identity(path) for label,(path,_) in entries.items()}:
            raise PermissionError("predecessor configuration changed during checkpoint")
        final=getattr(recheck,'fresh',recheck)
        if final() is not True:raise PermissionError("final maintenance check failed")
        raw=json.dumps(dict(version=1,scope="gold_v22_to_v23_private_backup",checkpoint=core,
            ancillary=records,writer_quiescence_verified=True,logical_cross_database_consistency_verified=False,
            restoration_authorized=False,deployment_authorized=False),sort_keys=True,separators=(",",":")).encode()
        fd=os.open(root/'v23-migration-backup.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        fsync_dir(extra);fsync_dir(root)
        return dict(core,migration_backup_sha256=hashlib.sha256(raw).hexdigest(),ancillary_files=len(records),
            restoration_authorized=False,deployment_authorized=False)
