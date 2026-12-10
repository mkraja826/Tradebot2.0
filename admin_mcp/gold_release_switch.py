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
        lines+=["Environment=PYTHONDONTWRITEBYTECODE=1","ExecStart=","ExecStart="+" ".join(argv)]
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
        final_check=getattr(recheck,'fresh',recheck)
        if (not stopped(after) or after.get("WorkingDirectory")!=str(root/target)
                or actual!=new or argv!=[expected_argv] or final_check() is not True):
            raise RuntimeError("selector effect unconfirmed; do not start or retry")
        return dict(symbol="XAUTUSD",environment="demo",selected_release=target,
                    previous_release=prior,selector_sha256=sha(new),selector_verified=True,
                    service_stopped=True,runtime_health_verified=False,
                    operation_authorized=False,execution_effect="selector_changed_only")

def prepare_paused_gate(gate,*,maintenance):
    """Provision the existing gate format while a trusted stopped guard is held.

    Never replace a stable lock inode or change an existing release policy.
    Only an empty or matching paused gate is accepted.
    """
    import fcntl
    from gold_runtime_gate import canonical,digest
    if os.geteuid()!=gate.owner:raise PermissionError("gate writer required")
    gate.trust_root(gate.root)
    with maintenance() as check:
        if check() is not True:raise PermissionError("maintenance unverified")
        lock=gate.root/"entry.lock"
        try:
            fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o644)
        except FileExistsError:pass
        else:
            try:os.fchmod(fd,0o644);os.fsync(fd)
            finally:os.close(fd)
        with gate._locked(fcntl.LOCK_EX):
            policy=gate.root/"entry.json"
            if os.path.lexists(policy):
                p=gate._read()
                if not p["paused"]:raise PermissionError("existing gate is not paused")
            else:
                p=dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha=gate.commit,
                       manifest_sha256=gate.manifest,generation=0,paused=True)
                if check() is not True:raise PermissionError("maintenance changed")
                fd=os.open(policy,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o644)
                with os.fdopen(fd,"wb") as f:
                    f.write(canonical(p));os.fchmod(f.fileno(),0o644);f.flush();os.fsync(f.fileno())
            d=os.open(gate.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(d)
            finally:os.close(d)
            if gate._read()!=p:raise RuntimeError("gate provisioning outcome uncertain")
            return dict(paused=True,generation=p["generation"],state_digest=digest(p))

def start_paused(*,gate,verify_release,maintenance,verify_runtime,root=RELEASES,call=systemctl):
    """Start only a verified selected candidate with the gate still paused.

    The maintenance guard holds the old owner lock. Release it before starting
    the new process so the runtime can acquire the same lock. The entry gate
    exclusive lock is held across start and verification. No entry resume.
    """
    import fcntl,re
    root=Path(root)
    target=release_name(gate.commit)
    if os.geteuid()!=gate.owner:raise PermissionError("gate writer required")
    with gate._locked(fcntl.LOCK_EX):
        p=gate._read()
        if not p["paused"]:raise PermissionError("paused gate required")
        expected=" ".join((PYTHON,*BASE_ARGS,"--entry-gate-commit",gate.commit,"--entry-gate-manifest",gate.manifest))
        def selected(state):
            return (state.get("WorkingDirectory")==str(root/target)
                    and state.get("NeedDaemonReload")=="no"
                    and re.findall(r"argv\[\]=([^;{}]+?)\s*;",state.get("ExecStart",""))==[expected])
        with maintenance() as check:
            before=unit_state(call)
            if (not stopped(before) or not selected(before) or check() is not True
                    or verify_release(root/target,target,gate.commit,gate.manifest) is not True):
                raise PermissionError("verified stopped candidate required")
        # The runtime itself must take the owner lock; do not hold it here.
        if unit_state(call)!=before or gate._read()!=p:raise PermissionError("startup state changed")
        call("start",UNIT)
        after=unit_state(call)
        pid=after.get("MainPID","")
        if (after.get("ActiveState")!="active" or after.get("SubState")!="running"
                or not pid.isdigit() or int(pid)<=0 or not selected(after)
                or gate._read()!=p or verify_runtime(int(pid),root/target,gate.commit,gate.manifest) is not True):
            raise RuntimeError("startup outcome unconfirmed; entry gate stays paused")
        return dict(selected_release=target,service_running=True,entry_paused=True,
                    runtime_identity_verified=True,reconciliation_verified=False,
                    operation_authorized=False,execution_effect="paused_runtime_started")

def resume_gate(gate,expected_state_digest,*,verify_ready):
    """CAS the entry gate only after an independently verified ready runtime.

    verify_ready is a trusted operational verifier, not a caller-supplied
    boolean or proof document. It must prove fresh flat and reconciled state,
    independent review and the operating window while the gate lock is held.
    """
    import fcntl
    from gold_runtime_gate import canonical,digest
    hex_value(expected_state_digest,64)
    if os.geteuid()!=gate.owner:raise PermissionError("gate writer required")
    with gate._locked(fcntl.LOCK_EX):
        p=gate._read()
        if not p["paused"] or digest(p)!=expected_state_digest:
            raise PermissionError("exact paused gate state required")
        if verify_ready() is not True:raise PermissionError("runtime readiness unverified")
        new=dict(p,paused=False,generation=p["generation"]+1)
        if new["generation"]>=2**63-1:raise ValueError("gate generation exhausted")
        path=gate.root/"entry.json";_,meta=read_selector(path,lambda p:p)
        replace_selector(path,canonical(new),meta)
        if gate._read()!=new:raise RuntimeError("resume outcome unconfirmed; do not replay")
        return dict(paused=False,generation=new["generation"],state_digest=digest(new),changed=True)
