"""Local-only coordinated V2/V3 -> V3 bootstrap/connector migration.

Install only from independently reviewed, protected code on the VM console.
This is not an MCP endpoint. It does not grant approval or alter trust keys,
policies, databases, systemd unit files, or trading services. An existing
transaction-bound upgrade approval and independent rollback authorization are
required. Host-specific commissioning is required before production use.
"""
import argparse
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import time

import approval_execution
import approval_intent
from approval_activation_guard import activation_lock, sync_directory
from approval_release_startup import read_config
from approval_rollback_authorization import consume
from approval_audit_chain import canonical as rollback_canonical
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import consolidated_package as package
import consolidated_recovery
import consolidated_service_inventory as inventory
import consolidated_staging as staging
import consolidated_migration_fence as fence
import consolidated_approval_continuity as continuity
import vm_release as release

BASE=Path("/opt/recover-admin-v2")
STATE=BASE/"consolidated-migration-state"
RECOVERY=BASE/"consolidated-recovery"
BOOTSTRAP=BASE/"bootstrap"
SOCKETS=("recover-admin-v2.socket","recover-admin-v2-control.socket",
         "recover-admin-operations.socket","recover-admin-host.socket")
GATEWAY="recover-admin-v2-approval.service"
TUNNEL="tb2-admin-tunnel.service"
SERVICES=(*SOCKETS,GATEWAY,TUNNEL)
TEMPLATES=("recover-admin-v2@","recover-admin-v2-control@",
           "recover-admin-operations@","recover-admin-host@",
           "recover-admin-shell-")
SYSTEMCTL="/usr/bin/systemctl"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(value):
    return sha(package._canonical(value))


def require_digest(value):
    if type(value) is not str or not re.fullmatch("[0-9a-f]{64}",value):
        raise ValueError("exact reviewed SHA-256 required")
    return value


def root_console():
    if os.geteuid()!=0 or not os.isatty(0) or not os.isatty(1):
        raise PermissionError("independent interactive root VM console required")
    staging._protected_directory(BASE)


def systemctl(*args,check=True):
    return subprocess.run([SYSTEMCTL,*args],check=check,capture_output=True,
                          text=True,timeout=20,env={"PATH":"/usr/bin:/bin","LANG":"C"}).stdout


def atomic_json(path,value):
    data=package._canonical(value)
    fd,name=tempfile.mkstemp(prefix=".migration-",dir=path.parent)
    temp=Path(name)
    try:
        with os.fdopen(fd,"wb") as stream:
            os.fchmod(stream.fileno(),0o600);stream.write(data)
            stream.flush();os.fsync(stream.fileno())
        os.replace(temp,path);sync_directory(path.parent)
    finally:
        if temp.exists():temp.unlink()


def private_state():
    STATE.mkdir(mode=0o700,exist_ok=True)
    staging._protected_directory(STATE)
    if stat.S_IMODE(STATE.stat().st_mode)!=0o700:
        raise PermissionError("private migration state required")
    return STATE


def state_document(path):
    return package._json(package._read(release.trusted(path),256*1024))


def current_code_matches(snapshot, root=BOOTSTRAP):
    staging._protected_directory(root)
    for name,d in snapshot["files"].items():
        if name.startswith("bootstrap/"):
            p=release.trusted(root/Path(name).relative_to("bootstrap"))
            if sha(package._read(p,4*1024*1024))!=d:
                raise PermissionError("installed bootstrap differs from retained code")


def existing_activation_lock():
    # Preserve the existing service identity's controller lock.
    import pwd
    lock=release.ROOT/".activation.lock"
    st=lock.lstat()
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_mode&0o077
            or st.st_uid!=pwd.getpwnam("recover-approval").pw_uid):
        raise PermissionError("existing controller lock unavailable")
    return activation_lock(release.ROOT)


def effective_units():
    rows={}
    for name in (*inventory.EXTERNAL,*inventory.PACKAGED):
        # The effective fragment and all resolved overrides must be trusted.
        result=systemctl("show",fence.inspection_unit(name),"--property=FragmentPath,DropInPaths,LoadState,NeedDaemonReload")
        fields=dict(line.split("=",1) for line in result.splitlines() if "=" in line)
        if fields.get("LoadState")!="loaded" or fields.get("NeedDaemonReload")!="no":
            raise RuntimeError("unit unavailable or pending reload: "+name)
        fragment=Path(fields["FragmentPath"])
        if not fragment.is_absolute():
            raise ValueError("effective fragment unavailable")
        paths=[fragment,*map(Path,fields.get("DropInPaths","").split())]
        if len(paths)>65 or len(set(paths))!=len(paths):
            raise ValueError("bounded effective unit files required")
        rows[name]={str(p):inventory._file_digest(p) for p in paths}
    return rows


def plan(commit,sequence,source,manifest_sha,recovery_sha):
    commit,source=package._revision(commit),package._revision(source)
    sequence=package._sequence(sequence)
    manifest_sha,recovery_sha=map(require_digest,(manifest_sha,recovery_sha))
    if release.active()!=source:
        raise PermissionError("exact active source required")
    source_kind=release.release_kind(source)
    if source_kind not in ("v2","v3"):
        raise PermissionError("supported signed source required")
    old_archive,old_sequence=release.verify(source)
    if source_kind=="v3":release.verify_selected_backend(source)
    if sequence<=old_sequence:
        raise PermissionError("release sequence must advance")
    report=release.review_consolidated_candidate(commit,sequence,source)
    if report["manifest_sha256"]!=manifest_sha:
        raise PermissionError("reviewed package digest mismatch")
    key=release.trusted(release.KEYS/"release.pub").read_bytes()
    backup=RECOVERY/(source+"-"+recovery_sha[:16])
    staging._protected_directory(backup)
    recovery=consolidated_recovery.verify_snapshot(backup,source,recovery_sha,key)
    if recovery["active_sequence"]!=old_sequence or recovery["bootstrap_signature_verified"]!=(source_kind=="v3"):
        raise PermissionError("recovery source format or sequence mismatch")
    snapshot=state_document(backup/"RECOVERY-INVENTORY.json")
    current_code_matches(snapshot)
    bundle=release.CONSOLIDATED_CANDIDATES/commit
    payload=package.verified_bootstrap_payload(package._read(bundle/"bootstrap.tar.gz"),
                                              commit,include_inventory=True)
    units=inventory.inspect(payload)
    if any(r["status"]!="observed" for r in units["units"]):
        raise RuntimeError("fixed unit baseline incomplete")
    # This migration deliberately preserves installed systemd fragments and
    # overrides. Unit changes (including new QA publisher) need separate review.
    differences=[r["unit"] for r in units["units"] if r["scope"]=="packaged" and not r["candidate_matches"]]
    if differences:
        raise RuntimeError("packaged unit differences require explicit provisioning: "+",".join(differences))
    fence.require_commissioned(systemctl)
    continuity.require_ready({"target":commit,"sequence":sequence,"manifest_sha256":manifest_sha},systemctl)
    if fence.inspect_marker() is not None:
        raise PermissionError("unresolved migration fence requires recovery")
    machine=release.trusted(Path("/etc/machine-id")).read_text().strip()
    return {"version":1,"source":source,"source_sequence":old_sequence,"target":commit,
            "sequence":sequence,"manifest_sha256":manifest_sha,"recovery_sha256":recovery_sha,
            "host_machine_sha256":sha(machine.encode()),"effective_units":effective_units(),
            "unit_inventory":units,"bootstrap_drift":recovery["bootstrap_drift"],
            "scope":"admin_bootstrap_and_connector_only"}


def config():
    cfg=read_config("/etc/recover-admin-v2/control.json")
    # The authenticated-connector grant is valid in the connector's trusted
    # transport, not for a locally created request. Require the existing
    # independently recorded approval for this console migration; never
    # synthesize a passkey record or alter the configured policy on disk.
    from connector_authorization import FIELD
    return cfg,{key:value for key,value in cfg["policy"].items() if key!=FIELD}


def connection(cfg):
    p=Path(cfg["approval_database"])
    if p!=Path("/var/lib/recover-approval/passkeys.sqlite") or p.resolve()!=p:
        raise PermissionError("unexpected approval ledger")
    return sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=3)


@contextmanager
def approval_ledger(cfg):
    # Preserve ownership of SQLite journals/WAL files. This selects only the
    # database's service identity; it is not evidence of operator approval.
    import pwd
    user=pwd.getpwnam("recover-approval")
    p=Path(cfg["approval_database"])
    if p!=Path("/var/lib/recover-approval/passkeys.sqlite") or p.resolve()!=p:
        raise PermissionError("unexpected approval ledger")
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=user.pw_uid or st.st_mode&0o077 or st.st_nlink!=1:
        raise PermissionError("existing private approval ledger required")
    old_gid=os.getegid()
    try:
        os.setegid(user.pw_gid)
        os.seteuid(user.pw_uid)
        with closing(connection(cfg)) as db:
            yield db
    finally:
        os.seteuid(0)
        os.setegid(old_gid)


def request(reviewed,expected_plan):
    """Create an existing upgrade intent, not an approval. No new policy."""
    if digest(reviewed)!=require_digest(expected_plan):
        raise PermissionError("independently reviewed plan digest required")
    cfg,policy=config()
    with approval_ledger(cfg) as db:
        rid,fp=approval_intent.create(db,policy,cfg["operator"],"upgrade_admin",
            {"root":str(release.ROOT),"from_commit":reviewed["source"],"commit_sha":reviewed["target"]})
    state=private_state()
    transaction=state/rid
    transaction.mkdir(mode=0o700)
    atomic_json(transaction/"plan.json",reviewed)
    atomic_json(transaction/"journal.json",{"request_id":rid,"fingerprint":fp,
                "plan_sha256":expected_plan,"phase":"requested"})
    sync_directory(state)
    return {"request_id":rid,"fingerprint":fp,"plan_sha256":expected_plan,
            "approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid,
            "deployment_authorized":False}


def transaction_for(rid):
    require_digest(rid)
    p=private_state()/rid
    staging._protected_directory(p)
    reviewed=state_document(p/"plan.json")
    journal=state_document(p/"journal.json")
    if journal["request_id"]!=rid or digest(reviewed)!=journal["plan_sha256"]:
        raise PermissionError("transaction binding mismatch")
    return p,reviewed,journal


def phase(p,journal,value):
    journal=dict(journal,phase=value)
    atomic_json(p/"journal.json",journal)
    return journal


def active_units():
    result=systemctl("list-units","--type=service","--state=running,activating,deactivating",
                     "--no-legend","--plain","--no-pager")
    return [line.split()[0] for line in result.splitlines() if line.split() and
            line.split()[0].startswith(TEMPLATES)]


def require_quiet():
    # Drain, never kill an active request or shell job.
    until=time.monotonic()+12
    while active_units() and time.monotonic()<until:
        time.sleep(.25)
    if active_units():raise RuntimeError("active Admin request or shell job remains")


def stop_admission():
    systemctl("stop",TUNNEL,*SOCKETS)
    require_quiet()


def start_admission():
    systemctl("start",*SOCKETS)
    systemctl("start",TUNNEL)


def require_active_admission():
    for name in SERVICES:
        if systemctl("is-active",name).strip()!="active":
            raise RuntimeError("expected active Admin service: "+name)


def prepare_bootstrap(p,reviewed):
    source=release.CONSOLIDATED_CANDIDATES/reviewed["target"]
    key=release.trusted(release.KEYS/"release.pub").read_bytes()
    root=staging._protected_directory(staging.RUNTIME_ROOT)
    if stat.S_IMODE(root.stat().st_mode)!=0o755:
        raise PermissionError("readable protected runtime root required")
    result=staging._stage(source,root,reviewed["target"],reviewed["sequence"],key,
                          reviewed["manifest_sha256"],runtime_readable=True)
    runtime=root/reviewed["target"]
    staging._verify_tree(runtime,reviewed["target"],reviewed["sequence"],key)
    next_tree=p/"next-bootstrap"
    if next_tree.exists():raise RuntimeError("existing migration tree; inspect journal")
    shutil.copytree(runtime/"bootstrap",next_tree)
    staging._runtime_permissions(next_tree)
    for path in reversed([next_tree,*next_tree.rglob("*")]):
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        try:os.fsync(fd)
        finally:os.close(fd)
    sync_directory(p)
    return result


def select(commit):
    # Preserve current pointer metadata and write under the existing activation lock.
    p=release.ROOT/"current"
    info=p.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1:
        raise PermissionError("unexpected current pointer")
    fd,name=tempfile.mkstemp(prefix=".consolidated-current-",dir=release.ROOT)
    temp=Path(name)
    try:
        with os.fdopen(fd,"w") as f:
            os.fchown(f.fileno(),info.st_uid,info.st_gid)
            os.fchmod(f.fileno(),stat.S_IMODE(info.st_mode))
            f.write(commit+"\n");f.flush();os.fsync(f.fileno())
        os.replace(temp,p);sync_directory(release.ROOT)
    finally:
        if temp.exists():temp.unlink()


def rollback_token(path,reviewed,*,minimum_seconds=0):
    from rollback_migration_binding import verify_response
    value=state_document(path)
    if type(value) is not dict or type(value.get("authorization")) is not dict:
        raise ValueError("independent rollback authorization required")
    key=release.trusted(release.KEYS/"rollback.pub").read_bytes()
    release_key=release.trusted(release.KEYS/"release.pub").read_bytes()
    # The signed nonce identifies the signer request. Its exact external
    # request binding must also be checked by the commissioning handoff.
    return verify_response(value,reviewed,value["authorization"].get("nonce"),
                           key,release_key,minimum_seconds=minimum_seconds)


def confirm_source(p,reviewed):
    if release.active()!=reviewed["source"]:
        raise PermissionError("source pointer changed")
    backup=RECOVERY/(reviewed["source"]+"-"+reviewed["recovery_sha256"][:16])
    snap=state_document(backup/"RECOVERY-INVENTORY.json")
    current_code_matches(snap)
    require_active_admission()


def install(rid,fp,expected_plan,rollback_path):
    p,reviewed,journal=transaction_for(rid)
    if journal["phase"]!="requested" or journal["fingerprint"]!=fp or journal["plan_sha256"]!=expected_plan:
        raise PermissionError("exact pending request required")
    def replan():
        return plan(reviewed["target"],reviewed["sequence"],reviewed["source"],
                    reviewed["manifest_sha256"],reviewed["recovery_sha256"])
    if digest(replan())!=expected_plan:
        raise PermissionError("reviewed host baseline changed")
    auth,sig,key=rollback_token(rollback_path,reviewed,minimum_seconds=120)
    prepare_bootstrap(p,reviewed)
    cfg,policy=config()
    with existing_activation_lock():
        if digest(replan())!=expected_plan:
            raise PermissionError("baseline changed before claim")
        confirm_source(p,reviewed)
        with approval_ledger(cfg) as db:
            approval_execution.claim(db,policy,cfg["operator"],rid,fp,reviewed["target"],
                                     activation_root=str(release.ROOT),source=reviewed["source"])
        journal=phase(p,journal,"claimed")
        try:
            fence.arm(rid,expected_plan)
            stop_admission()
            journal=phase(p,journal,"admission_stopped")
            confirm_current=release.active()
            if confirm_current!=reviewed["source"]:raise PermissionError("source changed")
            os.rename(BOOTSTRAP,p/"prior-bootstrap");sync_directory(BASE);sync_directory(p)
            journal=phase(p,journal,"prior_retained")
            os.rename(p/"next-bootstrap",BOOTSTRAP);sync_directory(BASE);sync_directory(p)
            journal=phase(p,journal,"backend_installed")
            select(reviewed["target"])
            journal=phase(p,journal,"target_selected")
            release.verify_selected_backend(reviewed["target"])
            def coherent_target():
                if release.active()!=reviewed["target"]:return False
                release.verify_selected_backend(reviewed["target"])
                return True
            fence.clear(rid,expected_plan,coherent_target)
            # Only now may fresh sessions enter the signed candidate.
            start_admission()
            from vm_control import serving_revision
            if serving_revision()!=reviewed["target"]:raise RuntimeError("fresh connector revision mismatch")
            require_active_admission()
            journal=phase(p,journal,"healthy")
            with approval_ledger(cfg) as db:
                approval_execution.record_outcome(db,rid,"succeeded")
            journal=phase(p,journal,"committed")
            return {"status":"succeeded","commit":reviewed["target"],"plan_sha256":expected_plan}
        except BaseException:
            # Never replay a claimed intent. Retain the journal and old code;
            # explicit recovery must inspect effects and use independent rollback
            # authorization whenever the target pointer has been selected.
            try:
                fence.arm(rid,expected_plan)
                stop_admission()
            except Exception:pass
            try:
                with approval_ledger(cfg) as db:
                    approval_execution.record_outcome(db,rid,"unknown")
            except Exception:pass
            raise


def recover_claim_state(db, rid, reviewed, journal, operator):
    """Reconcile the durable ledger with the filesystem journal, never replay."""
    row=db.execute("SELECT fingerprint,operator,commit_sha FROM execution_claims WHERE request_id=?",
                   (rid,)).fetchone()
    if row!=(journal["fingerprint"],operator,reviewed["target"]):
        raise PermissionError("matching durable migration claim required")
    outcomes=db.execute("SELECT event FROM execution_audit WHERE request_id=? AND event!='claimed'",
                        (rid,)).fetchall()
    if outcomes and outcomes!=[("unknown",)]:
        raise PermissionError("terminal migration outcome requires explicit review")
    return True


def classify_tree(path,source_snapshot,target_snapshot):
    # lstat distinguishes an absent directory from a broken symlink.
    try:path.lstat()
    except FileNotFoundError:return "absent"
    staging._protected_directory(path)
    for label,snapshot in (("source",source_snapshot),("target",target_snapshot)):
        try:current_code_matches(snapshot,path)
        except (OSError,ValueError):continue
        return label
    raise PermissionError("unrecognized recovery tree: "+str(path))


def recover(rid,expected_plan,rollback_path=None):
    from consolidated_recovery_layout import recovery_action
    p,reviewed,journal=transaction_for(rid)
    if journal["plan_sha256"]!=expected_plan or journal["phase"] in ("committed","recovered"):
        raise PermissionError("unresolved claimed migration required")
    with existing_activation_lock():
        cfg,_=config()
        with approval_ledger(cfg) as db:
            recover_claim_state(db,rid,reviewed,journal,cfg["operator"])
        selected=release.active()
        backup=RECOVERY/(reviewed["source"]+"-"+reviewed["recovery_sha256"][:16])
        snap=state_document(backup/"RECOVERY-INVENTORY.json")
        key=release.trusted(release.KEYS/"release.pub").read_bytes()
        consolidated_recovery.verify_snapshot(backup,reviewed["source"],reviewed["recovery_sha256"],key)
        bundle=release.CONSOLIDATED_CANDIDATES/reviewed["target"]
        staging._protected_directory(bundle)
        report=package.verify_signature(bundle,reviewed["target"],reviewed["sequence"],key)
        if report["manifest_sha256"]!=reviewed["manifest_sha256"]:
            raise PermissionError("reviewed recovery target mismatch")
        payload=package.verified_bootstrap_payload(package._read(bundle/"bootstrap.tar.gz"),
                                                  reviewed["target"],include_inventory=True)
        target_snapshot={"files":{"bootstrap/"+name:sha(raw) for name,raw in payload.items()}}
        prior=p/"prior-bootstrap"
        failed=p/"failed-bootstrap"
        def layout():
            return tuple(classify_tree(path,snap,target_snapshot) for path in (BOOTSTRAP,prior,failed))
        observed=layout()
        action=recovery_action(selected,reviewed["source"],reviewed["target"],*observed)
        if journal["phase"]=="requested":
            if selected!=reviewed["source"] or observed!=("source","absent","absent"):
                raise PermissionError("unexpected effects before claimed journal phase")
            journal=phase(p,journal,"claimed")
        rollback=None
        if selected==reviewed["target"]:
            # Never reuse a consumed or expired rollback authorization.
            # A new genuine signer approval is required when recovery was interrupted.
            if rollback_path is None:raise PermissionError("fresh independent rollback authorization required")
            rollback=rollback_token(rollback_path,reviewed)
            nonce=rollback[0]["nonce"]
            try:(release.ROOT/(".used-"+nonce)).lstat()
            except FileNotFoundError:pass
            else:raise PermissionError("rollback approval already consumed; obtain a new independent approval")
        fence.require_commissioned(systemctl)
        continuity.require_ready(reviewed,systemctl)
        fence.arm(rid,expected_plan)
        stop_admission()
        if release.active()!=selected or layout()!=observed:
            raise PermissionError("selection or verified recovery layout changed")
        try:
            if rollback is not None:
                auth,sig,rollback_key=rollback
                consume(release.ROOT,selected,reviewed["source"],auth,sig,rollback_key)
                journal=phase(p,journal,"rollback_claimed")
            if action=="retain_target_then_restore":
                os.rename(BOOTSTRAP,failed);sync_directory(p);sync_directory(BASE)
                journal=phase(p,journal,"failed_target_retained")
            if action in ("retain_target_then_restore","restore_prior"):
                os.rename(prior,BOOTSTRAP);sync_directory(p);sync_directory(BASE)
                journal=phase(p,journal,"source_backend_restored")
            current_code_matches(snap)
            if selected!=reviewed["source"]:select(reviewed["source"])
            journal=phase(p,journal,"source_selected")
            release.verify(reviewed["source"])
            release.verify_selected_backend(reviewed["source"])
            def coherent_source():
                if release.active()!=reviewed["source"]:return False
                current_code_matches(snap)
                release.verify(reviewed["source"])
                release.verify_selected_backend(reviewed["source"])
                return True
            fence.clear(rid,expected_plan,coherent_source)
            start_admission()
            from vm_control import serving_revision
            if serving_revision()!=reviewed["source"]:raise RuntimeError("source health not restored")
            require_active_admission()
            phase(p,journal,"recovered")
            return {"status":"source_restored","commit":reviewed["source"]}
        except BaseException:
            try:
                fence.arm(rid,expected_plan)
                stop_admission()
            except Exception:pass
            raise


def main():
    root_console()
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    for name in ("plan","request"):
        sub=commands.add_parser(name)
        sub.add_argument("--commit",required=True);sub.add_argument("--sequence",required=True,type=int)
        sub.add_argument("--source",required=True);sub.add_argument("--manifest-sha256",required=True)
        sub.add_argument("--recovery-sha256",required=True)
        if name=="request":sub.add_argument("--plan-sha256",required=True)
    for name in ("install","recover"):
        sub=commands.add_parser(name);sub.add_argument("--request-id",required=True)
        sub.add_argument("--plan-sha256",required=True)
        sub.add_argument("--rollback-authorization",type=Path,required=name=="install")
        if name=="install":sub.add_argument("--fingerprint",required=True)
    args=parser.parse_args()
    if args.command in ("plan","request"):
        reviewed=plan(args.commit,args.sequence,args.source,args.manifest_sha256,args.recovery_sha256)
        result={"plan":reviewed,"plan_sha256":digest(reviewed),"deployment_authorized":False}
        if args.command=="request":result=request(reviewed,args.plan_sha256)
    elif args.command=="install":
        result=install(args.request_id,args.fingerprint,args.plan_sha256,args.rollback_authorization)
    else:
        result=recover(args.request_id,args.plan_sha256,args.rollback_authorization)
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":
    main()
