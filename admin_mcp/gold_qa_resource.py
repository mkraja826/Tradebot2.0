"""Fixed minimized QA resource commissioning contract.

No configuration writes, service starts, raw scan details or broker access.
The host administrator must separately review and install the proposed mapping.
"""
import copy
import math
import os
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path

RESOURCE="gold-qa-coverage"
UNIT="recover-admin-gold-qa-coverage.service"
DESTINATION=Path("/var/lib/recover-admin-host/qa-snapshots/gold-qa-coverage.sqlite")
MAX_BYTES=16*1024*1024
MAX_ROWS=10000
MAX_AGE=3600

def propose(cfg):
    """Preserve unrelated existing resources; reject collisions."""
    result=copy.deepcopy(cfg)
    if set(result)!={"version","approval_database","units","configurations","databases","cleanup"} or result["version"]!=1:
        raise ValueError("existing host policy required")
    if type(result["databases"]) is not dict or type(result["units"]) is not list:
        raise ValueError("invalid resource inventory")
    existing=result["databases"].get(RESOURCE)
    if existing is not None and existing!=str(DESTINATION):
        raise PermissionError("QA resource collision")
    result["databases"][RESOURCE]=str(DESTINATION)
    # Do not add a service mutation grant: publication scheduling is a
    # separately reviewed fixed host operation, not an MCP restart authority.
    if len(result["databases"])>30:raise ValueError("resource bound exceeded")
    return result

def inspect_snapshot(path,now):
    """Return only coverage metadata and explicit freshness; never raw rows."""
    path=Path(path)
    s=path.lstat()
    if path.resolve()!=path or not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or not 0<s.st_size<=MAX_BYTES:
        raise PermissionError("bounded QA resource required")
    for suffix in ("-wal","-shm","-journal"):
        try:Path(str(path)+suffix).lstat()
        except FileNotFoundError:continue
        raise PermissionError("published QA resource must have no sidecars")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,MAX_BYTES)
        deadline=time.monotonic()+5
        db.set_progress_handler(lambda:int(time.monotonic()>deadline),1000)
        schema=db.execute("SELECT name,type,sql FROM sqlite_master ORDER BY name").fetchall()
        if schema!=[
            ("export_metadata","table","CREATE TABLE export_metadata(schema_version INTEGER NOT NULL,source_mtime_ns INTEGER NOT NULL,observed_at REAL NOT NULL,row_count INTEGER NOT NULL)"),
            ("scan_coverage","table","CREATE TABLE scan_coverage(boundary INTEGER NOT NULL,started REAL NOT NULL,finished REAL NOT NULL)")]:
            raise ValueError("unexpected minimized QA schema")
        if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise ValueError("QA integrity failure")
        metadata=db.execute("SELECT schema_version,source_mtime_ns,observed_at,row_count FROM export_metadata LIMIT 2").fetchall()
        count,latest=db.execute("SELECT count(*),max(finished) FROM scan_coverage").fetchone()
        invalid=db.execute("SELECT count(*) FROM scan_coverage WHERE typeof(boundary)!='integer' OR boundary<0 OR typeof(started) NOT IN ('integer','real') OR typeof(finished) NOT IN ('integer','real') OR started<0 OR finished<started OR finished>?",(now+5,)).fetchone()[0]
    after=path.lstat()
    if (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)!=(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns):
        raise ValueError("QA resource changed during inspection")
    if len(metadata)!=1 or invalid or not 0<count<=MAX_ROWS:
        raise ValueError("invalid QA coverage")
    version,mtime,observed,declared=metadata[0]
    if version!=1 or declared!=count or type(mtime) is not int or mtime<=0 or any(type(x) not in (int,float) or not math.isfinite(x) or x<0 or x>now+5 for x in (observed,latest)):
        raise ValueError("invalid QA metadata")
    source_age=now-mtime/1e9
    if source_age<0 or observed<mtime/1e9 or latest>observed+5:
        raise ValueError("invalid QA timing")
    ages={"publication_age_seconds":round(now-observed,3),"source_age_seconds":round(source_age,3),"latest_scan_age_seconds":round(now-latest,3)}
    return dict(resource=RESOURCE,status="fresh" if max(ages.values())<=MAX_AGE else "stale",rows=count,integrity="ok",bytes=s.st_size,**ages,
                scan_detail_included=False,broker_evidence_verified=False,execution_effect="none")

def inspect_registered(cfg,now=None):
    """Distinguish mapping, availability, integrity and freshness."""
    if cfg.get("databases",{}).get(RESOURCE)!=str(DESTINATION):
        return {"resource":RESOURCE,"status":"not_provisioned","execution_effect":"none"}
    try:
        from vm_release import trusted
        path=trusted(DESTINATION)
        if path.stat().st_mode&0o077:
            raise PermissionError("private QA resource required")
        return inspect_snapshot(path,time.time() if now is None else now)
    except (OSError,ValueError,sqlite3.Error):
        return {"resource":RESOURCE,"status":"unavailable_or_invalid","execution_effect":"none"}
