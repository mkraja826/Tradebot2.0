"""Keep the existing approval-only HTTPS gateway independent of migration.

The gateway still uses its existing Access policy and independent signer.
It cannot issue or execute requests. Only root-reviewed signed code is used.
No provisioning or service mutation occurs in this module.
"""
from pathlib import Path
import re
import stat
import consolidated_staging as staging
import vm_release as release
from rollback_signer_runtime import runtime_path,pin_tree

GATEWAY="recover-admin-v2-approval.service"
SIGNER="recover-rollback.service"
PYTHON="/opt/recover-admin-v2/venv/bin/python"
DROPIN=Path("/etc/systemd/system")/(GATEWAY+".d")/"98-independent-approval.conf"

def gateway_override(commit):
    entry=runtime_path(commit)/"bootstrap"/"approval_gateway.py"
    return ("[Service]\nExecStart=\nExecStart="+PYTHON+" -I -B "+str(entry)+
            "\nSupplementaryGroups=recover-rollback-ipc\n").encode("ascii")

def require_ready(reviewed,systemctl):
    commit=reviewed["target"]
    tree=runtime_path(commit)
    pin_tree(tree)
    key=release.trusted(release.KEYS/"release.pub").read_bytes()
    verified=staging._verify_tree(tree,commit,reviewed["sequence"],key)
    if verified["manifest_sha256"]!=reviewed["manifest_sha256"]:
        raise PermissionError("independent approval runtime differs from reviewed package")
    if release.trusted(DROPIN).read_bytes()!=gateway_override(commit):
        raise PermissionError("independent approval gateway override required")
    for unit,entry,user in (
        (GATEWAY,"approval_gateway.py","recover-approval"),
        (SIGNER,"rollback_signer_runtime.py","recover-rollback")):
        raw=systemctl("show",unit,"--property=LoadState,NeedDaemonReload,ActiveState,UnitFileState,User,ExecStart,SupplementaryGroups,DropInPaths")
        fields=dict(line.split("=",1) for line in raw.splitlines() if "=" in line)
        if (fields.get("LoadState")!="loaded" or fields.get("NeedDaemonReload")!="no"
                or fields.get("ActiveState")!="active" or fields.get("UnitFileState")!="enabled"
                or fields.get("User")!=user):
            raise RuntimeError("independent approval service not ready: "+unit)
        expected=PYTHON+" -I -B "+str(tree/"bootstrap"/entry)
        # Exact single argv; systemd also includes metadata about the command.
        args=re.findall(r"argv\[\]=([^;{}]+?)\s*;",fields.get("ExecStart",""))
        if args!=[expected]:
            raise PermissionError("unexpected independent approval executable: "+unit)
        if unit==GATEWAY:
            if str(DROPIN) not in fields.get("DropInPaths","").split() or "recover-rollback-ipc" not in fields.get("SupplementaryGroups","").split():
                raise PermissionError("independent gateway socket access not commissioned")
    # Do not infer actual passkey availability from a running service.
    import pwd
    import sqlite3
    from contextlib import closing
    from approval_rollback_service import protected
    uid=pwd.getpwnam("recover-rollback").pw_uid
    ledger=Path("/var/lib/recover-rollback/approvals.sqlite")
    protected(ledger,uid,0o600)
    cfg=__import__("approval_release_startup").read_config("/etc/recover-admin-v2/control.json")
    with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        if not db.execute("SELECT 1 FROM credentials WHERE operator=? LIMIT 1",(cfg["operator"],)).fetchone():
            raise PermissionError("independent rollback credential not enrolled")
    return True
