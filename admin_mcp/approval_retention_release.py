"""Offline release verification and rollback planning; never changes live state."""
import hashlib
import re
import stat
from pathlib import Path

def verify_release(directory,manifest):
    root=Path(directory)
    if not root.is_dir() or root.is_symlink() or not manifest:
        raise ValueError("invalid release")
    actual={p.name for p in root.iterdir()}
    if actual!=set(manifest): raise ValueError("unexpected release contents")
    for name,digest in manifest.items():
        if not re.fullmatch("[A-Za-z0-9_.-]+",name) or name in (".","..") or not re.fullmatch("[0-9a-f]{64}",digest):
            raise ValueError("invalid manifest")
        path=root/name
        if not stat.S_ISREG(path.lstat().st_mode) or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError("release mismatch")
    return True

def rollback_plan(current,previous,*,schema_compatible):
    if not all(isinstance(x,str) and re.fullmatch("[0-9a-f]{40}",x) for x in (current,previous)) or current==previous or schema_compatible is not True:
        raise ValueError("unsafe rollback")
    return {"from":current,"to":previous,"preserve_retention_database":True,"requires_operator_approval":True,"executed":False}
