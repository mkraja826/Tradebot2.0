"""Isolated development startup only. No live unit or arbitrary command selection."""
import os
import json
import re
import stat
import sqlite3
import subprocess
from pathlib import Path
from approval_release_manager import ReleaseManager
from approval_activation_guard import protected_read,check_pin
from enrollment_controller import check_scope

def read_config(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path: raise ValueError("canonical config required")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode & 0o022 or st.st_nlink!=1:
            raise PermissionError("administrator-owned configuration required")
        data=f.read(16385)
    if len(data)>16384: raise ValueError("oversized configuration")
    return json.loads(data)

def load(path):
    cfg=read_config(path)
    if set(cfg)!={"root","operator","policy","health_port","rollback_uid"}: raise ValueError("invalid configuration")
    root=Path(cfg["root"])
    if not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",str(root)) or root.resolve()!=root or not (root/"ISOLATED_TEST_ONLY").is_file(): raise ValueError("isolated root required")
    check_scope(cfg["operator"],cfg["policy"])
    uid=cfg["rollback_uid"]
    if type(uid) is not int or uid<=0 or uid==os.geteuid(): raise ValueError("distinct signer required")
    key=protected_read(root,"release.pub")
    check_pin(key,protected_read(root,"trusted-release.sha256").decode().strip())
    def connect(name):
        p=root/name
        if p.resolve()!=p or not p.is_file(): raise ValueError("ledger unavailable")
        return sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=3)
    def release(commit):
        if not re.fullmatch("[0-9a-f]{40}",commit): raise ValueError("invalid commit")
        directory=root/"metadata"/commit
        if directory.resolve()!=directory: raise ValueError("invalid metadata path")
        return json.loads(protected_read(directory,"manifest.json",limit=65536)),protected_read(directory,"manifest.sig"),key
    def restart(commit):
        # Fixed isolated unit; no service name or command from tool arguments.
        subprocess.run(["/usr/bin/systemctl","--user","restart","recover-release-isolated.service"],check=True,timeout=20,env={"PATH":"/usr/bin:/bin","XDG_RUNTIME_DIR":"/run/user/"+str(os.geteuid())},capture_output=True)
    return ReleaseManager(root,cfg["policy"],cfg["operator"],lambda:connect("approvals.sqlite"),release,cfg["health_port"],(str(root/"rollback.sock"),uid),lambda:connect("rollback.sqlite"),restart=restart)
