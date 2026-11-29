"""Candidate only. Provisioning and trusted approval writer are separate gates."""
import os
import stat
import pwd
import grp
import json
import socket
import sqlite3
from pathlib import Path
from contextlib import closing
from approval_rollback_ipc import serve

def protected(path,owner,mode,directory=False):
    path=Path(path)
    if not path.is_absolute() or ".." in path.parts: raise PermissionError("unsafe absolute path")
    for parent in reversed(path.parents):
        ancestor=parent.lstat()
        if not stat.S_ISDIR(ancestor.st_mode) or ancestor.st_uid not in (0,owner) or ancestor.st_mode & 0o022:
            raise PermissionError("unsafe signer ancestor")
    st=path.lstat()
    if st.st_uid!=owner or stat.S_IMODE(st.st_mode)!=mode or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) or (not directory and st.st_nlink!=1):
        raise PermissionError("unsafe signer path")

def main():
    uid=pwd.getpwnam("recover-rollback").pw_uid
    client=pwd.getpwnam("recover-approval").pw_uid
    if uid<=0 or client<=0 or uid==client or os.geteuid()!=uid: raise PermissionError("wrong identity")
    config=Path("/etc/recover-rollback")
    state=Path("/var/lib/recover-rollback")
    runtime=Path("/run/recover-rollback")
    protected(config,0,0o755,True)
    protected(config/"policy.json",0,0o644)
    protected(state,uid,0o700,True)
    protected(state/"signing.key",uid,0o600)
    protected(state/"approvals.sqlite",uid,0o600)
    protected(runtime,uid,0o750,True)
    group=grp.getgrnam("recover-rollback-ipc").gr_gid
    if runtime.stat().st_gid!=group: raise PermissionError("wrong socket group")
    for suffix in ("-wal","-shm","-journal"):
        sidecar=state/("approvals.sqlite"+suffix)
        if sidecar.exists() or sidecar.is_symlink(): protected(sidecar,uid,0o600)
    policy=json.loads((config/"policy.json").read_text())
    key=(state/"signing.key").read_bytes()
    if len(key)!=32: raise ValueError("invalid signing key")
    uri=(state/"approvals.sqlite").as_uri()+"?mode=rw"
    with closing(sqlite3.connect(uri,uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchone()!=("ok",): raise ValueError("ledger integrity")
        for table in ("admin_intents","recorded_approvals","credentials","execution_claims","execution_audit"):
            db.execute("SELECT 1 FROM "+table+" LIMIT 1")
    path=runtime/"signer.sock"
    if path.exists() or path.is_symlink(): raise FileExistsError("stale socket requires operator review")
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        os.chown(path,-1,group)
        path.chmod(0o660)
        listener.listen(8)
        try: serve(listener,uri,policy,key,client)
        finally: path.unlink()

if __name__=="__main__": main()
