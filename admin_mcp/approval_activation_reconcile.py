"""Isolated reconciliation never retries activation or restores the database."""
import os
import stat
import re
from pathlib import Path
from approval_activation_guard import activation_lock,sync_directory,check_pin,protected_read
from approval_signed_release import verify

def durable_release(directory):
    for path in Path(directory).iterdir():
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError("invalid release file")
            os.fsync(fd)
        finally: os.close(fd)
    sync_directory(directory)
    sync_directory(Path(directory).parent)

def reconcile(root,commit,manifest,signature,public_key):
    root=Path(root).resolve()
    if not root.is_relative_to(Path("/tmp")) or not (root/"ISOLATED_TEST_ONLY").is_file() or not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("invalid isolated target")
    with activation_lock(root):
        check_pin(public_key,protected_read(root,"trusted-release.sha256").decode("ascii").strip())
        active=root/"active"
        if not active.is_symlink() or os.readlink(active)!="releases/"+commit:
            return "manual_review_required"
        if (root/"releases").is_symlink(): raise ValueError("invalid release parent")
        target=root/"releases"/commit
        verify(target,commit,manifest,signature,public_key,root/"retention.sqlite")
        durable_release(target)
        sync_directory(root)
        return "verified_active"
