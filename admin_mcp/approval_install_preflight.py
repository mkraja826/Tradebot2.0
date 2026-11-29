"""Read-only preflight; never installs, changes permissions or starts services."""
import os
import stat
from pathlib import Path

def check_path(path,uid,gid,mode,directory=False):
    p=Path(path)
    s=p.lstat()
    kind=stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(s.st_mode) or (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode))!=(uid,gid,mode):
        raise ValueError("unsafe ownership, type or mode: "+str(p))
    return True

def check_identities(approval,audit,signer):
    if any(type(x) is not int or x<=0 for x in (approval,audit,signer)) or len({approval,audit,signer})!=3:
        raise ValueError("service identities must be distinct and non-root")

def check_candidate(expected,actual):
    import re
    if not isinstance(expected,str) or not re.fullmatch("[0-9a-f]{40}",expected) or actual!=expected:
        raise ValueError("candidate mismatch")
