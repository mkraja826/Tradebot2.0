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
        record=json.loads(line)
        if set(record)!={"sequence","previous","snapshot","mac"}:
            raise ValueError("invalid record")
        mac=record.pop("mac")
        expected=hmac.new(key,canonical(record),hashlib.sha256).hexdigest()
        if record["sequence"]!=count+1 or record["previous"]!=previous or not hmac.compare_digest(mac,expected):
            raise ValueError("audit chain invalid")
        previous=mac
        count+=1
    return count,previous

def append(path,key,snapshot):
    """Collector only. External checkpoints required to detect tail deletion."""
    fd=os.open(path,os.O_RDWR|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"r+b") as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        count,previous=verify(stream,key)
        record={"sequence":count+1,"previous":previous,"snapshot":snapshot}
        record["mac"]=hmac.new(key,canonical(record),hashlib.sha256).hexdigest()
        stream.write(canonical(record)+b"\n")
        stream.flush()
        os.fsync(stream.fileno())
        return record["sequence"],record["mac"]
