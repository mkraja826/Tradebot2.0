"""Signer-owned directory; bootstrap must be explicitly authorized offline."""
import os
import json
import tempfile
import fcntl
from pathlib import Path
from approval_checkpoint_signer import advance
from approval_audit_chain import canonical

def load(path):
    obj=json.loads(Path(path).read_bytes())
    if set(obj)!={"checkpoint","signature"}:
        raise ValueError("invalid retention")
    return obj["checkpoint"],bytes.fromhex(obj["signature"])

def retain(directory,archive,key,archive_id,private_key,*,bootstrap=False):
    directory=Path(directory)
    target=directory/"latest.json"
    fd=os.open(directory/"lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"rb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if bootstrap:
            if target.exists(): raise ValueError("already initialized")
            previous=None
        else:
            previous=load(target)
        with open(archive,"rb") as stream:
            fcntl.flock(stream,fcntl.LOCK_SH)
            checkpoint,signature=advance(stream,key,archive_id,private_key,previous)
            fd,name=tempfile.mkstemp(dir=directory)
            try:
                with os.fdopen(fd,"wb") as out:
                    os.fchmod(out.fileno(),0o640)
                    out.write(canonical({"checkpoint":checkpoint,"signature":signature.hex()}))
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(name,target)
                dfd=os.open(directory,os.O_DIRECTORY)
                try: os.fsync(dfd)
                finally: os.close(dfd)
            finally:
                if os.path.exists(name): os.unlink(name)
            return checkpoint
