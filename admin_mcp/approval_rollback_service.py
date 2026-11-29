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

from contextlib import contextmanager

@contextmanager
def protected_fd(path,owner,mode,directory=False):
    path=Path(path)
    if not path.is_absolute() or ".." in path.parts or path==Path("/"):
        raise PermissionError("unsafe absolute path")
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC
    fd=os.open("/",flags)
    try:
        for part in path.parts[1:-1]:
            st=os.fstat(fd)
            if st.st_uid not in (0,owner) or st.st_mode & 0o022:
                raise PermissionError("unsafe signer ancestor")
            child=os.open(part,flags,dir_fd=fd)
            os.close(fd)
            fd=child
        st=os.fstat(fd)
        if st.st_uid not in (0,owner) or st.st_mode & 0o022:
            raise PermissionError("unsafe signer ancestor")
        leaf=os.open(path.name,flags if directory else os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
        try:
            st=os.fstat(leaf)
            if st.st_uid!=owner or stat.S_IMODE(st.st_mode)!=mode or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)) or (not directory and st.st_nlink!=1):
                raise PermissionError("unsafe signer path")
            yield leaf
        finally: os.close(leaf)
    finally: os.close(fd)

def protected(path,owner,mode,directory=False):
    with protected_fd(path,owner,mode,directory): pass

def protected_read(path,owner,mode,limit):
    with protected_fd(path,owner,mode) as fd:
        with os.fdopen(os.dup(fd),"rb") as stream:
            data=stream.read(limit+1)
        if len(data)>limit: raise ValueError("oversized protected file")
        return data

def check_sidecars(state,uid):
    for suffix in ("-wal","-shm","-journal"):
        sidecar=state/("approvals.sqlite"+suffix)
        try: protected(sidecar,uid,0o600)
        except FileNotFoundError: pass

class ProtectedConnection(sqlite3.Connection):
    def validate_filesystem(self):
        self.filesystem_validator()

    def commit(self):
        self.validate_filesystem()
        super().commit()
        self.validate_filesystem()

@contextmanager
def protected_database(state,uid):
    # Pin the private directory, not the database fd: SQLite needs adjacent journals.
    with protected_fd(state,uid,0o700,True) as directory:
        anchored=Path("/proc/self/fd")/str(directory)
        ledger=os.open("approvals.sqlite",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=directory)
        try:
            expected=os.fstat(ledger)
            if not stat.S_ISREG(expected.st_mode) or expected.st_uid!=uid or stat.S_IMODE(expected.st_mode)!=0o600 or expected.st_nlink!=1:
                raise PermissionError("unsafe ledger")
            pinned=os.fstat(directory)
            def validate():
                current=os.stat("approvals.sqlite",dir_fd=directory,follow_symlinks=False)
                if (current.st_dev,current.st_ino)!=(expected.st_dev,expected.st_ino) or current.st_nlink!=1 or current.st_uid!=uid or stat.S_IMODE(current.st_mode)!=0o600:
                    raise PermissionError("ledger substitution")
                with protected_fd(state,uid,0o700,True) as actual:
                    st=os.fstat(actual)
                    if (st.st_dev,st.st_ino)!=(pinned.st_dev,pinned.st_ino): raise PermissionError("state directory substitution")
                for suffix in ("-wal","-shm","-journal"):
                    try: st=os.stat("approvals.sqlite"+suffix,dir_fd=directory,follow_symlinks=False)
                    except FileNotFoundError: continue
                    if not stat.S_ISREG(st.st_mode) or st.st_uid!=uid or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:
                        raise PermissionError("unsafe sidecar")
            validate()
            uri=(anchored/"approvals.sqlite").as_uri()+"?mode=rw&nofollow=1"
            with closing(sqlite3.connect(uri,uri=True,timeout=3,factory=ProtectedConnection)) as db:
                db.filesystem_validator=validate
                validate()
                yield db
                validate()
        finally: os.close(ledger)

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
    check_sidecars(state,uid)
    policy=json.loads(protected_read(config/"policy.json",0,0o644,65536))
    key=protected_read(state/"signing.key",uid,0o600,32)
    if len(key)!=32: raise ValueError("invalid signing key")
    uri=(state/"approvals.sqlite").as_uri()+"?mode=rw"
    with protected_database(state,uid) as db:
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
        try: serve(listener,uri,policy,key,client,connection_factory=lambda: protected_database(state,uid))
        finally: path.unlink()

if __name__=="__main__": main()
