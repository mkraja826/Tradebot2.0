"""Read-only archive export. Compression is outside the trading process."""
from hashlib import sha256
from pathlib import Path
import gzip
import json
import os
from .decision_evidence import secure, Store, PATH, MIB, decode


def configured(env):
    return Store(PATH,days=int(env.get("GOLD_EVIDENCE_DAYS","7")),
                 mib=int(env.get("GOLD_EVIDENCE_MIB","256")))


def inspect(store):
    with store.reader() as db:
        db.execute("BEGIN")
        oldest,latest,retained=db.execute("select min(at),max(at),count(*) from scans").fetchone()
        coverage={}
        if db.execute("select 1 from sqlite_master where type='table' and name='coverage'").fetchone():
            cur=db.execute("select saved,expired,evicted,starts,drops,errors,incomplete from coverage")
            counts=cur.fetchone()
            if counts:coverage=dict(zip([x[0] for x in cur.description],counts))
        pages=db.execute("pragma page_count").fetchone()[0]
        reusable=db.execute("pragma freelist_count").fetchone()[0]
        page=db.execute("pragma page_size").fetchone()[0]
    return dict(**coverage,retained=retained,coverage_basis="persisted_lower_bound",oldest=oldest,latest=latest,allocated_bytes=pages*page,
                used_bytes=(pages-reusable)*page,limit_bytes=store.mib*MIB,
                retention_days=store.days)


def _publish(path, write):
    """No partial final files and no replacement of an existing export."""
    import tempfile
    fd,name=tempfile.mkstemp(dir=path.parent,prefix=".evidence-")
    try:
        with os.fdopen(fd,"w+b") as f:
            write(f)
            f.flush()
            os.fsync(f.fileno())
        if os.name=="nt":
            # Windows rename, unlike POSIX rename, never replaces an existing file.
            os.rename(name,path)
            name=None
        else:os.link(name,path)
    finally:
        if name is not None:os.unlink(name)
    if os.name=="posix":
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)


def _snapshot(store,output,identity):
    # Copy already-compressed records under one read transaction. Release the
    # database before decoding or compressing. Never consume journal rows.
    digest=sha256()
    output.seek(1024)
    with store.reader() as db:
        db.execute("BEGIN")
        where=" from scans where at>=? and at<?"
        args=identity["start"],identity["end"]
        count,ceiling=db.execute("select count(*),max(id)"+where,args).fetchone()
        seen=last=0
        for i,blob in db.execute("select id,payload"+where+" order by id",args):
            if not last<i or not 0<len(blob)<=65536:raise ValueError("invalid scan")
            data=i.to_bytes(8,"big")+len(blob).to_bytes(4,"big")+blob
            output.write(data)
            digest.update(data)
            last=i
            seen+=1
        if seen!=count or last!=(ceiling or 0):raise ValueError("snapshot incomplete")
    header=dict(identity,rows=count,maximum_source_id=last,snapshot_sha256=digest.hexdigest())
    output.seek(0)
    output.write(json.dumps(header).encode().ljust(1024))


def _validate(path,meta):
    digest=sha256()
    count=0
    with gzip.open(path,"rb") as stream:
        while line:=stream.readline(524289):
            if not line.endswith(b"\n") or len(line)>524288:raise ValueError("archive line")
            digest.update(line)
            count+=1
    if (count!=meta["rows"] or digest.hexdigest()!=meta["content_sha256"]
        or path.stat().st_size!=meta["bytes"]):
        raise ValueError("archive incomplete")


def archive(store,target,start,end):
    """One immutable export per target. Retry the same target to resume."""
    import shutil
    target=Path(target).absolute()
    if not 0<=start<end or target.parent.resolve()!=target.parent or store.path.parent.resolve() in target.parents:
        raise ValueError("separate private destination required")
    state=inspect(store)
    pending=target.with_name(target.name+".snapshot")
    receipt=target.with_name(target.name+".receipt.json")
    for path in (target,pending,receipt):secure(path,optional=True)
    identity=dict(start=start,end=end,source=sha256(str(store.path.absolute()).encode()).hexdigest())
    def matches(meta):
        if any(meta[k]!=v for k,v in identity.items()):raise FileExistsError("different interval or source")
        return meta
    if receipt.exists():
        meta=matches(json.loads(receipt.read_bytes()))
        _validate(target,meta)
        if pending.exists():
            with pending.open("rb") as f:header=matches(json.loads(f.read(1024)))
            if header["snapshot_sha256"]==meta["snapshot_sha256"]:pending.unlink()
        return meta
    if not pending.exists():
        if target.exists():raise FileExistsError("untracked target")
        if shutil.disk_usage(target.parent).free<store.reserve*MIB+3*state["allocated_bytes"]:
            raise OSError("low_space")
        _publish(pending,lambda f:_snapshot(store,f,identity))
    with pending.open("rb") as snap:
        meta=matches(json.loads(snap.read(1024)))
        def compress(f):
            raw=sha256()
            content=sha256()
            last=0
            with gzip.GzipFile(fileobj=f,filename="",mode="wb",mtime=0,compresslevel=4) as out:
                for _ in range(meta["rows"]):
                    h=snap.read(12)
                    i=int.from_bytes(h[:8],"big")
                    n=int.from_bytes(h[8:],"big")
                    if len(h)!=12 or not last<i or not 0<n<=65536:raise ValueError("bad snapshot")
                    b=snap.read(n)
                    raw.update(h+b)
                    row=decode(b)
                    if not start<=row["at"]<end:raise ValueError("outside interval")
                    line=json.dumps(row,allow_nan=False,separators=(",",":")).encode()+b"\n"
                    out.write(line)
                    content.update(line)
                    last=i
            if snap.read(1) or last!=meta["maximum_source_id"] or raw.hexdigest()!=meta["snapshot_sha256"]:
                raise ValueError("snapshot integrity")
            meta.update(content_sha256=content.hexdigest(),bytes=f.tell())
        if target.exists():
            # Crash after publishing data and before the receipt. Reconstruct
            # independently and verify the existing file before accepting it.
            import tempfile
            with tempfile.TemporaryFile(dir=target.parent) as scratch:compress(scratch)
        else:_publish(target,compress)
    _validate(target,meta)
    _publish(receipt,lambda f:f.write(json.dumps(meta,sort_keys=True).encode()))
    pending.unlink()
    return meta
