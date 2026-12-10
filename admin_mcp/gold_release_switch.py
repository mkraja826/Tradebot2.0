"""Fixed Gold demo release selector; never starts/stops services or sends orders.

Requires a trusted maintenance boundary and an independently verified release.
The caller must retain the boundary through selection and subsequent
commissioning. Selecting a release is not proof of a healthy runtime.
"""
import os
import stat
import tempfile
import subprocess
from pathlib import Path
from gold_release_registry import protected_directory,hex_value,sha
from vm_release import trusted

UNIT="recover-gold-v2-mark-demo.service"
UNIT_DIR=Path("/etc/systemd/system")/(UNIT+".d")
SELECTOR="zzzzzz-recover-gold-project.conf"
RELEASES=Path("/opt/recover-gold/releases")
BASELINE="gold-v21-management-window-05"
PYTHON="/usr/bin/python3"
BASE_ARGS=("-m","recover_trading.gold_v2_mark_runtime","--execute-demo",
           "--legacy-gold-stopped","--entry-qa","--adaptive-entry")

def release_name(commit):
    return "gold-v21-consolidated-"+hex_value(commit,40)

def render(root,release,commit=None,manifest=None):
    if release!=BASELINE and release!=release_name(commit):
        raise ValueError("unexpected release name")
    lines=["[Service]","WorkingDirectory="+str(root/release)]
    if release!=BASELINE:
        hex_value(manifest,64)
        argv=(PYTHON,*BASE_ARGS,"--entry-gate-commit",commit,"--entry-gate-manifest",manifest)
        lines+=["ExecStart=","ExecStart="+" ".join(argv)]
    return ("\n".join(lines)+"\n").encode("ascii")

def systemctl(*args):
    return subprocess.run(["/usr/bin/systemctl",*args],check=True,capture_output=True,
                          text=True,timeout=20,env={"PATH":"/usr/bin:/bin","LANG":"C"}).stdout

def unit_state(call=systemctl):
    raw=call("show",UNIT,"--property=ActiveState,SubState,MainPID,ControlPID,WorkingDirectory,NeedDaemonReload,ExecStart")
    return dict(line.split("=",1) for line in raw.splitlines() if "=" in line)

def stopped(s):
    return (s.get("ActiveState")=="inactive" and s.get("SubState")=="dead"
            and s.get("MainPID")=="0" and s.get("ControlPID")=="0"
            and s.get("NeedDaemonReload")=="no")

def read_selector(path,trust):
    p=trust(path);st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>4096:
        raise PermissionError("bounded single-link selector required")
    return p.read_bytes(),st

def replace_selector(path,raw,metadata):
    fd,name=tempfile.mkstemp(prefix=".gold-selector-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            os.fchown(f.fileno(),metadata.st_uid,metadata.st_gid)
            os.fchmod(f.fileno(),stat.S_IMODE(metadata.st_mode))
            f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(name,path)
        d=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        if os.path.exists(name):os.unlink(name)

def select(*,commit,manifest,expected_selector_sha256,direction,maintenance,verify_release,
           root=RELEASES,unit_dir=UNIT_DIR,call=systemctl,trust=trusted,directory=protected_directory):
    """CAS one fixed selector while the service is stopped.

    maintenance is a trusted held boundary yielding a fresh recheck. The
    verification callback must validate signed source inventory, not accept
    caller-supplied flags. No start/restart is attempted; an uncertain result
    leaves the caller responsible for inspecting the stopped service.
    """
    commit=hex_value(commit,40);manifest=hex_value(manifest,64)
    hex_value(expected_selector_sha256,64)
    if direction not in ("deploy","rollback"):raise ValueError("unsupported direction")
    root=Path(root);unit_dir=Path(unit_dir)
    directory(root);directory(unit_dir)
    candidate=release_name(commit)
    prior=BASELINE if direction=="deploy" else candidate
    target=candidate if direction=="deploy" else BASELINE
    path=unit_dir/SELECTOR
    directory(root/target)
    with maintenance() as recheck:
        if recheck() is not True:raise PermissionError("maintenance boundary unverified")
        before=unit_state(call)
        if not stopped(before) or before.get("WorkingDirectory")!=str(root/prior):
            raise PermissionError("exact stopped source required")
        old,metadata=read_selector(path,trust)
        if sha(old)!=expected_selector_sha256 or old!=render(root,prior,commit,manifest):
            raise PermissionError("selector source mismatch")
        if verify_release(root/target,target,commit,manifest) is not True:
            raise PermissionError("target release unverified")
        new=render(root,target,commit,manifest)
        if recheck() is not True or unit_state(call)!=before:
            raise PermissionError("maintenance state changed")
        current,_=read_selector(path,trust)
        if current!=old:raise PermissionError("selector changed")
        replace_selector(path,new,metadata)
        call("daemon-reload")
        after=unit_state(call)
        actual,_=read_selector(path,trust)
        expected_argv=" ".join((PYTHON,*BASE_ARGS) if target==BASELINE else
                               (PYTHON,*BASE_ARGS,"--entry-gate-commit",commit,"--entry-gate-manifest",manifest))
        import re
        argv=re.findall(r"argv\[\]=([^;{}]+?)\s*;",after.get("ExecStart",""))
        if (not stopped(after) or after.get("WorkingDirectory")!=str(root/target)
                or actual!=new or argv!=[expected_argv] or recheck() is not True):
            raise RuntimeError("selector effect unconfirmed; do not start or retry")
        return dict(symbol="XAUTUSD",environment="demo",selected_release=target,
                    previous_release=prior,selector_sha256=sha(new),selector_verified=True,
                    service_stopped=True,runtime_health_verified=False,
                    operation_authorized=False,execution_effect="selector_changed_only")
