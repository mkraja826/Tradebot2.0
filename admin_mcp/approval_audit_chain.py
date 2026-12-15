"""Trusted collector primitive; key and archive must be inaccessible to approval writer."""
import hashlib
import hmac
import json
import os
import fcntl

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")

def verify(stream,key):
    if len(key)<32:
        raise ValueError("short audit key")
    stream.seek(0)
    previous="0"*64
    count=0
    for line in stream:
        if not line.endswith(b"\n"):
            raise ValueError("incomplete audit record")
        record=json.loads(line)
        if canonical(record)+b"\n" != line:
            raise ValueError("noncanonical audit record")
        if set(record)!={"sequence","previous","snapshot","mac"}:
            raise ValueError("invalid record")
        mac=record.pop("mac")
        expected=hmac.new(key,canonical(record),hashlib.sha256).hexdigest()
        if type(record["sequence"]) is not int or record["sequence"]!=count+1 or record["previous"]!=previous or not hmac.compare_digest(mac,expected):
            raise ValueError("audit chain invalid")
        previous=mac
        count+=1
    return count,previous

def append(path,key,snapshot,*,checkpoint_loader=None):
    """Collector only. External checkpoints required to detect tail deletion."""
    flags=os.O_RDWR|os.O_APPEND|os.O_NOFOLLOW
    if checkpoint_loader is None:
        flags |= os.O_CREAT
    fd=os.open(path,flags,0o600)
    with os.fdopen(fd,"r+b") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        if checkpoint_loader is not None:
            from approval_audit_checkpoint import verify_checkpoint
            archive_id,checkpoint,signature,public_key=checkpoint_loader()
            count,previous=verify_checkpoint(stream,key,archive_id,checkpoint,signature,public_key)
        else:
            count,previous=verify(stream,key)
        record={"sequence":count+1,"previous":previous,"snapshot":snapshot}
        record["mac"]=hmac.new(key,canonical(record),hashlib.sha256).hexdigest()
        stream.write(canonical(record)+b"\n")
        stream.flush()
        os.fsync(stream.fileno())
        return record["sequence"],record["mac"]
