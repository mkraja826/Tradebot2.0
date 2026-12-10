"""Persistent fail-closed admission fence for an interrupted Admin migration.

This module is candidate code. The fixed drop-ins must be independently
commissioned before migration; it never installs units or changes policies.
Only the approved installer, under its existing activation lock, arms or
clears the fence. A reboot does not remove the marker.
"""
import os
import re
import stat
import json
from pathlib import Path
from approval_activation_guard import sync_directory

MARKER=Path("/opt/recover-admin-v2/consolidated-migration-fence")
SYSTEMD=Path("/etc/systemd/system")
DROPIN="99-recover-consolidated-fence.conf"
UNITS=("recover-admin-v2.socket","recover-admin-v2-control.socket",
       "recover-admin-operations.socket","recover-admin-host.socket",
       "recover-admin-v2-approval.service","tb2-admin-tunnel.service",
       "recover-admin-v2@.service","recover-admin-v2-control@.service",
       "recover-admin-operations@.service","recover-admin-host@.service")

def dropin():
    return ("[Unit]\nConditionPathExists=!"+str(MARKER)+"\n").encode("ascii")

def proposals():
    return {str(SYSTEMD/(name+".d")/DROPIN):dropin().decode("ascii") for name in UNITS}

def binding(rid,plan_sha):
    for value in (rid,plan_sha):
        if type(value) is not str or not re.fullmatch("[0-9a-f]{64}",value):
            raise ValueError("exact transaction binding required")
    return {"version":1,"request_id":rid,"plan_sha256":plan_sha}

def inspect_marker(path=MARKER):
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd,"rb") as stream:
        st=os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1:
            raise PermissionError("unsafe migration fence")
        raw=stream.read(4097)
    if len(raw)>4096:raise ValueError("oversized migration fence")
    value=json.loads(raw)
    if type(value) is not dict or set(value)!={"version","request_id","plan_sha256"} or value!=binding(value["request_id"],value["plan_sha256"]):
        raise ValueError("invalid migration fence")
    return value

def arm(rid,plan_sha,path=MARKER):
    """Caller must hold the existing activation lock and an approved claim."""
    value=binding(rid,plan_sha)
    if inspect_marker(path)==value:return
    # Exclusive creation means an unrelated or corrupt fence never gets
    # overwritten. Even a torn marker remains present and blocks admission.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(json.dumps(value,sort_keys=True,separators=(",",":")).encode("ascii"))
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(path.parent)

def clear(rid,plan_sha,verify_coherent,path=MARKER):
    """Only the caller's verified coherent selection may reopen admission."""
    if inspect_marker(path)!=binding(rid,plan_sha):
        raise PermissionError("matching persistent migration fence required")
    if verify_coherent() is not True:
        raise PermissionError("coherent selection not verified")
    path.unlink()
    sync_directory(path.parent)

def inspection_unit(name):
    """Resolve a template through a fixed, never-started inspection instance."""
    return name.replace("@.service","@commissioning-inspect.service")

def effective_conditions(name):
    """Read structured systemd conditions; systemctl show prints [unprintable]."""
    import subprocess
    def call(*args):
        raw=subprocess.run(["/usr/bin/busctl","--system","--json=short",*args],
            check=True,capture_output=True,text=True,timeout=10,
            env={"PATH":"/usr/bin:/bin","LANG":"C"}).stdout
        if len(raw)>65536:raise ValueError("oversized systemd response")
        return json.loads(raw)
    service="org.freedesktop.systemd1"
    loaded=call("call",service,"/org/freedesktop/systemd1",
                service+".Manager","LoadUnit","s",name)
    data=loaded.get("data")
    if loaded.get("type")!="o" or type(data) is not list or len(data)!=1 or not isinstance(data[0],str) or not re.fullmatch("/org/freedesktop/systemd1/unit/[A-Za-z0-9_]+",data[0]):
        raise ValueError("invalid systemd unit object")
    value=call("get-property",service,data[0],service+".Unit","Conditions")
    if value.get("type")!="a(sbbsi)" or type(value.get("data")) is not list:
        raise ValueError("invalid systemd condition response")
    return value["data"]

def require_commissioned(systemctl,conditions=effective_conditions):
    """Fail closed until exact protected drop-ins are actually effective."""
    from vm_release import trusted
    for name in UNITS:
        path=SYSTEMD/(name+".d")/DROPIN
        if trusted(path).read_bytes()!=dropin():
            raise PermissionError("migration fence drop-in differs: "+name)
        query=inspection_unit(name)
        result=systemctl("show",query,"--property=LoadState,NeedDaemonReload,DropInPaths")
        fields=dict(line.split("=",1) for line in result.splitlines() if "=" in line)
        if fields.get("LoadState")!="loaded" or fields.get("NeedDaemonReload")!="no":
            raise RuntimeError("migration fence unit not loaded: "+name)
        if str(path) not in fields.get("DropInPaths","").split():
            raise PermissionError("migration fence drop-in not effective: "+name)
        records=conditions(query)
        matching=[row for row in records if type(row) is list and len(row)==5 and
                  row[0]=="ConditionPathExists" and row[3]==str(MARKER)]
        if len(matching)!=1 or matching[0][1] is not False or matching[0][2] is not True or type(matching[0][4]) is not int:
            raise PermissionError("effective negated migration fence not confirmed: "+name)
    return True
