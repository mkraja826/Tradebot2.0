"""Build a minimized QA coverage snapshot without copying scan detail or trading state.

Fixed source is the existing read-only diagnostics export. The dedicated root
publication directory must be provisioned separately. No broker connections,
policy registration, service restarts or changes to the source are performed.
"""
import hashlib
import math
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
from contextlib import closing

SOURCE=Path("/var/lib/recover-mcp-snapshots/gold-v2/entry_qa.sqlite")
DESTINATION=Path("/var/lib/recover-admin-host/qa-snapshots/gold-qa-coverage.sqlite")
MAX_BYTES=16*1024*1024
MAX_ROWS=10000
MAX_AGE=3600


def _read_coverage(source,now):
    source=Path(source)
    info=source.lstat()
    if (source.resolve()!=source or not stat.S_ISREG(info.st_mode)
            or info.st_nlink!=1 or not 0<info.st_size<=MAX_BYTES):
        raise PermissionError("bounded regular QA snapshot required")
    if not 0<=now-info.st_mtime<=MAX_AGE:
        raise ValueError("QA source export timestamp stale or future")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,MAX_BYTES)
        deadline=time.monotonic()+5
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),1000)
        schema=db.execute("SELECT name,type,sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if schema!=[("scans","table","CREATE TABLE scans(boundary INTEGER,started REAL,finished REAL,detail TEXT)")]:
            raise ValueError("unexpected QA export schema")
        if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise ValueError("QA export integrity failure")
        # No detail column, positions, orders, account identifiers or credentials.
        rows=db.execute("SELECT boundary,started,finished FROM scans ORDER BY boundary,started,finished LIMIT ?",(MAX_ROWS+1,)).fetchall()
    after=source.lstat()
    if (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise ValueError("QA source changed during observation")
    if not 0<len(rows)<=MAX_ROWS:
        raise ValueError("bounded nonempty QA coverage required")
    for boundary,started,finished in rows:
        if (type(boundary) is not int or boundary<0 or
                any(type(x) not in (int,float) or not math.isfinite(x) or x<0 for x in (started,finished))
                or finished<started or finished>now+5):
            raise ValueError("invalid scan timing")
    return rows,info.st_mtime_ns


def _publish(source,dest,now):
    """Private fixture helper; production caller fixes and checks the paths."""
    dest=Path(dest)
    if dest.parent.resolve()!=dest.parent or not dest.parent.is_dir():
        raise PermissionError("protected snapshot directory required")
    rows,source_mtime=_read_coverage(source,now)
    if dest.is_symlink():
        raise PermissionError("unexpected destination symlink")
    fd,name=tempfile.mkstemp(prefix=".qa-",suffix=".sqlite",dir=dest.parent)
    os.close(fd)
    temp=Path(name)
    try:
        with closing(sqlite3.connect(temp)) as db,db:
            db.execute("CREATE TABLE scan_coverage(boundary INTEGER NOT NULL,started REAL NOT NULL,finished REAL NOT NULL)")
            db.executemany("INSERT INTO scan_coverage VALUES (?,?,?)",rows)
            db.execute("CREATE TABLE export_metadata(schema_version INTEGER NOT NULL,source_mtime_ns INTEGER NOT NULL,observed_at REAL NOT NULL,row_count INTEGER NOT NULL)")
            db.execute("INSERT INTO export_metadata VALUES (1,?,?,?)",(source_mtime,now,len(rows)))
            if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
                raise ValueError("QA coverage integrity failure")
        if temp.stat().st_size>MAX_BYTES:
            raise ValueError("QA coverage output exceeds bound")
        with temp.open("rb") as stream:
            digest=hashlib.file_digest(stream,"sha256").hexdigest()
            os.fsync(stream.fileno())
        os.replace(temp,dest)
        directory=os.open(dest.parent,os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
        return dict(status="published_coverage",rows=len(rows),sha256=digest,
                    source_export_age_seconds=round(now-source_mtime/1e9,3),
                    latest_scan_age_seconds=round(now-max(row[2] for row in rows),3),
                    scan_detail_included=False,broker_evidence_verified=False,
                    trading_execution_effect="none")
    finally:
        if temp.exists():temp.unlink()


def publish():
    """Publish only the fixed QA coverage artifact after separate provisioning."""
    from host_operations import trusted_directory
    if os.geteuid()!=0:
        raise PermissionError("root-owned publication required")
    trusted_directory(DESTINATION.parent)
    if DESTINATION.parent.stat().st_mode&0o077:
        raise PermissionError("private QA export directory required")
    return _publish(SOURCE,DESTINATION,time.time())


def main():
    import json
    # The unit uses a fixed interpreter and module; no caller-selected paths.
    try:
        print(json.dumps(publish(),sort_keys=True))
    except Exception as exc:
        # Never publish raw source records or exception payloads to the journal.
        print(json.dumps(dict(status="publication_failed",error_type=type(exc).__name__,
                              trading_execution_effect="none"),sort_keys=True))
        raise SystemExit(1)


if __name__=="__main__":
    main()
