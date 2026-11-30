"""Local process exclusion only; legacy service must be stopped independently."""
import fcntl
import os
import stat
from contextlib import contextmanager

@contextmanager
def exclusive_worker(directory):
    """Use a dedicated, operator-provisioned private runtime directory."""
    dfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(dfd)
        if info.st_uid!=os.geteuid() or info.st_mode & 0o077:
            raise PermissionError("private worker directory required")
        fd=os.open("btc-v3.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC,
                   0o600,dir_fd=dfd)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode & 0o077:
                raise PermissionError("invalid worker lock")
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("BTC V3 worker already active") from None
            yield
        finally:
            os.close(fd)
    finally:
        os.close(dfd)
