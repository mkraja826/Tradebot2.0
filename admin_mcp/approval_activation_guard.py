"""Fixture trust boundary: pins must be provisioned independently of release inputs."""
import os
import fcntl
import stat
import hashlib
import hmac
from contextlib import contextmanager
from pathlib import Path

def check_pin(key,pin):
    if not hmac.compare_digest(hashlib.sha256(key).hexdigest(),pin):
        raise PermissionError("untrusted release key")

@contextmanager
def activation_lock(root):
    fd=os.open(Path(root)/".activation.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("invalid lock")
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)

def sync_directory(root):
    fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)

def protected_read(root,name,*,limit=128):
    """Isolated fixture owner is trusted; reject writable-by-others roots and keys."""
    fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        if st.st_uid!=os.geteuid() or st.st_mode & 0o022:
            raise PermissionError("unsafe trust directory")
        keyfd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(keyfd,"rb") as stream:
            st=os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:
                raise PermissionError("unsafe trust file")
            data=stream.read(limit+1)
            if len(data)>limit: raise ValueError("oversized trust file")
            return data
    finally: os.close(fd)
