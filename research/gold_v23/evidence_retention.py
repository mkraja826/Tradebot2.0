"""Read-only archive export. Compression is outside the trading process."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import gzip
import json
import os
import sqlite3
from .decision_evidence import APP, Store, PATH, MIB, decode


def configured(env):
    return Store(PATH,days=int(env.get("GOLD_EVIDENCE_DAYS","7")),
                 mib=int(env.get("GOLD_EVIDENCE_MIB","256")))


def inspect(store):
    with closing(sqlite3.connect(store.path.absolute().as_uri()+"?mode=ro",uri=True,timeout=.2)) as db:
        db.execute("pragma query_only=ON")
        if db.execute("pragma application_id").fetchone()[0]!=APP or db.execute("pragma user_version").fetchone()[0]!=1:
            raise ValueError("unrecognized evidence")
        oldest,latest=db.execute("select min(at),max(at) from scans").fetchone()
        pages=db.execute("pragma page_count").fetchone()[0]
        reusable=db.execute("pragma freelist_count").fetchone()[0]
        page=db.execute("pragma page_size").fetchone()[0]
    return dict(oldest=oldest,latest=latest,allocated_bytes=pages*page,
                used_bytes=(pages-reusable)*page,limit_bytes=store.mib*MIB,
                retention_days=store.days)


def archive(store,target,start,end):
    """Copy an explicit half-open interval without clearing any records."""
    target=Path(target).absolute()
    if not 0<=start<end or target.parent.resolve()!=target.parent or store.path.parent.resolve() in target.parents:
        raise ValueError("separate private destination required")
    inspect(store)
    digest=sha256()
    count=0
    with closing(sqlite3.connect(store.path.absolute().as_uri()+"?mode=ro",uri=True,timeout=.2)) as db:
        db.execute("pragma query_only=ON")
        ceiling=db.execute("select max(id) from scans").fetchone()[0] or 0
        cursor=0
        with open(target,"xb",opener=lambda name,flags:os.open(name,flags,0o600)) as raw:
            with gzip.GzipFile(fileobj=raw,mode="wb",mtime=0,compresslevel=4) as file:
                while True:
                    rows=db.execute("select id,payload from scans where id>? and id<=? and at>=? and at<? order by id limit 128",
                                    (cursor,ceiling,start,end)).fetchall()
                    if not rows:break
                    for cursor,data in rows:
                        line=json.dumps(decode(data),allow_nan=False,separators=(",",":")).encode()+b"\n"
                        digest.update(line)
                        file.write(line)
                        count+=1
            raw.flush()
            os.fsync(raw.fileno())
    verified=sha256()
    with gzip.open(target,"rb") as data:
        for line in data:verified.update(line)
    if verified.digest()!=digest.digest():raise ValueError("archive verification failed")
    return dict(rows=count,content_sha256=digest.hexdigest(),bytes=target.stat().st_size,
                maximum_source_id=ceiling,start=start,end=end)
