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
