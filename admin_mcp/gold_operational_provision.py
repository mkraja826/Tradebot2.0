"""Console-only wiring of reviewed Gold providers into existing infrastructure.

Requires the independently authorized Admin installation to be complete first.
Never stops/starts Gold, selects its release, reads credentials or edits journals.
Each exact plan is claimed once and retains configuration backups on uncertainty.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess
import tempfile
import consolidated_package as package
from consolidated_staging import _private_write,_sync_dir
from gold_package_binding import bound_policy
from gold_release_registry import (BASE_ROOT,STAGING_ROOT,POLICY,ADMIN_BINDING_POLICY,
    OperationalReview,Registry,verify_composite_package,bounded,decode,protected_directory)
from gold_release_switch import UNIT,release_name,BASELINE
from gold_runtime_gate import ROOT,canonical,hex_value
from vm_release import trusted
import vm_release as release
import gold_v23_namespace_provision as v23_namespace

UNITS=('recover-gold-control.service','recover-gold-control.socket')
SYSTEMD=Path('/etc/systemd/system')
DASHBOARD=Path('/opt/recover-dashboard/releases/recover-gold-pin-v1/backend/src/tradebot/dashboard_export_adapter.py')
DASHBOARD_ALIAS=Path('/opt/recover-dashboard/nexustrade-current/backend/src/tradebot/dashboard_export_adapter.py')
DASHBOARD_BASE_SHA='bad8fd9ed66d5478b3aefebc9cf7ae7dc4bb72925876db1dbf758d952927363e'
# Exact predecessor retained in the verified a0c57a8 signed recovery inventory.
DASHBOARD_HELPER_BASE_SHA='ba18b3baee8d8614a42aaeb9ba37f1d9d8d559358a32e56d31a4054bde6abe79'
DASHBOARD_UNIT='nexustrade-dashboard.service'


def strategy_policy_state(policy):
    """Read existing local policy only; creation is an approved apply effect."""
    from gold_release_registry import v22_review_policy
    if not v22_review_policy(policy):return None
    import pwd
    from gold_maintenance_checkpoint import SOURCE
    path=SOURCE/'strategy-policy.sqlite';owner=pwd.getpwnam('recovertrading').pw_uid
    parent=SOURCE.lstat()
    if SOURCE.resolve()!=SOURCE or not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=owner or parent.st_mode&0o022:
        raise PermissionError('trusted Gold data directory required')
    if not os.path.lexists(path):return dict(path=str(path),present=False,owner=owner)
    info=path.lstat()
    if (path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
            or info.st_uid!=owner or info.st_mode&0o077):
        raise PermissionError('private stable Gold strategy policy required')
    registry=strategy_registry(policy)
    return dict(path=str(path),present=True,owner=owner,device=info.st_dev,inode=info.st_ino,policy=registry.snapshot())


def strategy_registry(policy):
    """Load only the registry from the already verified signed Gold target."""
    from gold_maintenance_checkpoint import SOURCE
    raw=strategy_registry_source(policy)
    namespace={'__name__':'_reviewed_gold_strategy_registry'}
    exec(compile(raw,'reviewed_strategy_registry.py','exec'),namespace)
    return namespace['Registry'](SOURCE/'strategy-policy.sqlite')


def strategy_registry_source(policy):
    path=STAGING_ROOT/policy['commit']/'package/research/gold_v22/strategy_registry.py'
    raw=bounded(path,65536)
    from gold_release_registry import (blob,ADAPTIVE_SL_REVIEW_POLICY,ACTIVE_V22_REVIEW_POLICY,
        SIX_STRATEGY_REVIEW_POLICY,VOLATILITY_ADVISORY_REVIEW_POLICY)
    if policy==VOLATILITY_ADVISORY_REVIEW_POLICY:
        provenance=SIX_STRATEGY_REVIEW_POLICY
    else:
        provenance=ACTIVE_V22_REVIEW_POLICY if policy==ADAPTIVE_SL_REVIEW_POLICY else policy
    if blob(raw)!=provenance['patch_blobs']['research/gold_v22/strategy_registry.py']:
        raise PermissionError('signed registry source mismatch')
    return raw


def provision_strategy_policy(policy,expected):
    if expected is None:return
    if strategy_policy_state(policy)!=expected:raise PermissionError('strategy policy changed after plan')
    if expected['present']:return  # Preserve all existing modes/revisions/audit.
    import pwd
    owner=pwd.getpwnam('recovertrading')
    if owner.pw_uid!=expected['owner']:raise PermissionError('Gold owner changed')
    # Never initialize SQLite as root inside a service-writable directory.
    script="""import os,sys
path=sys.argv[1]
fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
os.close(fd)
namespace={'__name__':'_reviewed_gold_strategy_registry'}
exec(compile(sys.stdin.buffer.read(),'reviewed_strategy_registry.py','exec'),namespace)
namespace['Registry'](path).initialize()
"""
    subprocess.run(['/usr/bin/python3','-I','-B','-c',script,expected['path']],
        input=strategy_registry_source(policy),user=owner.pw_uid,group=owner.pw_gid,extra_groups=[],
        env={'PATH':'/usr/bin:/bin','LANG':'C'},capture_output=True,timeout=20,check=True)
    verified=strategy_policy_state(policy)
    if not verified['present']:raise RuntimeError('strategy policy initialization unconfirmed')
    path=Path(expected['path'])
    with path.open('rb') as stream:os.fsync(stream.fileno())
    _sync_dir(path.parent)

def root_console():
    from consolidated_host_installer import root_console as require_console
    require_console()

def activation_lock():
    from consolidated_host_installer import existing_activation_lock
    return existing_activation_lock()

def unit_state(name):
    result=subprocess.run(['/usr/bin/systemctl','show',name,
        '--property=LoadState,ActiveState,SubState,MainPID,NRestarts,WorkingDirectory,ControlPID,NeedDaemonReload'],
        capture_output=True,text=True,timeout=20,env={'PATH':'/usr/bin:/bin','LANG':'C'})
    state=dict(line.split('=',1) for line in result.stdout.splitlines() if '=' in line)
    if result.returncode and state.get('LoadState')!='not-found':raise RuntimeError('unit observation unavailable')
    if not state:raise RuntimeError('empty unit observation')
    return state

def file_state(path):
    try:info=path.lstat()
    except FileNotFoundError:return None
    trusted(path)
    if info.st_nlink!=1 or not stat.S_ISREG(info.st_mode) or info.st_size>262144:
        raise PermissionError('protected bounded configuration required')
    raw=bounded(path,262144)
    return dict(sha256=package._sha(raw),mode=stat.S_IMODE(info.st_mode),uid=info.st_uid,gid=info.st_gid)

def inputs(commit,sequence,manifest):
    commit=package._revision(commit);sequence=package._sequence(sequence);hex_value(manifest,64)
    if release.active()!=commit:raise PermissionError('authorized Admin installation must be completed first')
    release.verify_selected_backend(commit)
    bundle=release.CONSOLIDATED_CANDIDATES/commit
    key=bounded(release.KEYS/'release.pub',32)
    report,policy=bound_policy(bundle,commit,sequence,public_key=key)
    if report['manifest_sha256']!=manifest:raise PermissionError('exact signed Admin envelope required')
    stage=protected_directory(STAGING_ROOT/policy['commit'])
    verify_gold_package(protected_directory(BASE_ROOT/policy['base_release']),
        protected_directory(stage/'package'),stage,policy)
    review=OperationalReview(policy['commit'],policy['manifest_sha256'],commit,manifest).inspect(policy['base_manifest_sha256'])
    payload=package.verified_bootstrap_payload(package._read(bundle/'bootstrap.tar.gz'),commit)
    binding=dict(version=1,admin_commit=commit,sequence=sequence,admin_manifest_sha256=manifest)
    files={POLICY:canonical(policy),ADMIN_BINDING_POLICY:canonical(binding)}
    if policy.get('version')==4:files[v23_namespace.CONFIG]=v23_namespace.configuration(policy)
    files.update({SYSTEMD/name:payload['systemd/'+name] for name in UNITS})
    files.update(dashboard_files(payload))
    if policy.get('version')==4:files.update(v23_dashboard_files(payload,policy))
    return policy,review,files

BRIDGE_DIR=Path('/opt/recover-dashboard/strategy-policy-bridge')
BRIDGE_UNIT_BASE_SHA='a2faf8fa8c2f8c9873b561edafb7cac425589d6ae7541ae4e39fc3ca16811e81'
V23_DASHBOARD_SOURCES={
    'dashboard_launcher.py':('gold_v23_dashboard_launcher.py','c423e6cba92b0512ea1819424df0ee996c556b9b4b94a17ae092c790dc4bd89c'),
    'policy_bridge.py':('gold_strategy_policy_bridge.py','0099d5d23ac031bbaa5b67349d3bae67a593e411fb9a299498a5e549ffd4eac3'),
}

def render_v23_dashboard_source(raw,commit):
    import re
    if not re.fullmatch('[0-9a-f]{40}',commit) or raw.count(b'V23_PACKAGE=None')!=1:
        raise ValueError('exact signed dashboard binding required')
    path=str(BASE_ROOT/release_name(commit))
    return raw.replace(b'V23_PACKAGE=None',('V23_PACKAGE='+repr(path)).encode('ascii'))

def render_v23_bridge_unit(raw):
    """Preserve existing arguments and sandbox; add one fixed writable path."""
    suffix=b'\n[Service]\nReadWritePaths=/var/lib/recover-trading/gold-v23-execution\n'
    if package._sha(raw)==BRIDGE_UNIT_BASE_SHA:return raw+suffix
    if raw.endswith(suffix) and package._sha(raw[:-len(suffix)])==BRIDGE_UNIT_BASE_SHA:return raw
    raise PermissionError('existing policy bridge unit differs from reviewed baseline')

def v23_previous_binding(policy):
    """Read-only verification of the immediately preceding signed V2.3."""
    if type(policy.get("predecessor")) is not dict:
        raise PermissionError("signed immediate V2.3 predecessor required")
    from gold_release_registry import validate_v23_policy
    try:previous=decode(bounded(POLICY,65536))
    except FileNotFoundError as exc:
        raise PermissionError('previous signed Gold policy unavailable') from exc
    if previous.get('version')!=4 or previous.get('commit')==policy['commit']:
        raise PermissionError('distinct signed V2.3 predecessor required')
    validate_v23_policy(previous,previous['commit'],previous['manifest_sha256'])
    validate_v23_policy(policy,policy['commit'],policy['manifest_sha256'])
    for field in ('base_release','base_manifest_sha256','base_composite_commit',
                  'configuration_sha256','operating_configuration'):
        if previous[field]!=policy[field]:
            raise PermissionError('V2.3 predecessor configuration or base differs')
    q=decode(bounded(ADMIN_BINDING_POLICY,4096))
    if (type(q) is not dict or set(q)!={'version','admin_commit','sequence','admin_manifest_sha256'}
            or type(q['version']) is not int or q['version']!=1):
        raise ValueError('exact previous Admin envelope policy required')
    ac=package._revision(q['admin_commit']);seq=package._sequence(q['sequence'])
    md=hex_value(q['admin_manifest_sha256'],64)
    expected=dict(commit=previous['commit'],manifest_sha256=previous['manifest_sha256'],
        admin_commit=ac,admin_manifest_sha256=md,sequence=seq)
    if policy.get('predecessor')!=expected:
        raise PermissionError('signed immediate predecessor binding differs from installed policy')
    bundle=release.CONSOLIDATED_CANDIDATES/ac
    key=bounded(release.KEYS/'release.pub',32)
    report,bound=bound_policy(bundle,ac,seq,public_key=key)
    if (report.get('signature_verified') is not True or
            report.get('manifest_sha256')!=md or bound!=previous):
        raise PermissionError('previous Admin binding unverified')
    registered=Registry(ROOT).inspect(previous['commit'],previous['manifest_sha256'])
    if any(registered.get(k) is not True for k in ('integrity_verified','signature_verified','registered')):
        raise PermissionError('previous Gold registration unverified')
    prior=BASE_ROOT/release_name(previous['commit'])
    verify_target(prior,previous)
    observed=unit_state(UNIT)
    if observed.get('WorkingDirectory')!=str(prior) or observed.get('ControlPID')!='0':
        raise PermissionError('exact stable V2.3 predecessor required')
    payload=package.verified_bootstrap_payload(package._read(bundle/'bootstrap.tar.gz'),ac)
    return previous,payload


def v23_dashboard_files(payload,policy):
    # Existing unit arguments and PIN-aware backend are unchanged. The signed
    # launcher and bridge are rendered with the exact verified release path.
    files={};prior=None
    for name,(source,baseline) in V23_DASHBOARD_SOURCES.items():
        target=BRIDGE_DIR/name
        raw=render_v23_dashboard_source(payload[source],policy['commit'])
        old=file_state(target)
        if old is None:
            raise PermissionError('dashboard bridge differs from reviewed baseline')
        if old['sha256'] not in (baseline,package._sha(raw)):
            if prior is None:prior=v23_previous_binding(policy)
            prev,prev_payload=prior
            previous_raw=render_v23_dashboard_source(prev_payload[source],prev['commit'])
            if old['sha256']!=package._sha(previous_raw):
                raise PermissionError('dashboard bridge differs from reviewed baseline')
        files[target]=raw
    unit=SYSTEMD/'recover-strategy-policy-bridge.service'
    files[unit]=render_v23_bridge_unit(bounded(unit,16384))
    return files

def dashboard_files(payload):
    """Exact reviewed reader overlay; never replace arbitrary dashboard code."""
    if DASHBOARD_ALIAS.resolve(strict=True)!=DASHBOARD:raise PermissionError('reviewed dashboard release required')
    adapter=payload['gold_dashboard_adapter_payload.py'];helper=payload['gold_reporting_snapshot.py']
    old=file_state(DASHBOARD)
    if old is None or old['sha256'] not in (DASHBOARD_BASE_SHA,package._sha(adapter)):
        raise PermissionError('dashboard reporting adapter differs from reviewed baseline')
    helper_path=DASHBOARD.with_name('gold_reporting_snapshot.py');previous=file_state(helper_path)
    if previous is not None and previous['sha256'] not in (DASHBOARD_HELPER_BASE_SHA,package._sha(helper)):raise PermissionError('unexpected dashboard reporting helper')
    return {DASHBOARD:adapter,helper_path:helper}

def v23_upgrade_boundary(policy,previous,gold):
    """Read exact stopped and paused predecessor; never stop or pause it."""
    from gold_release_switch import stopped
    from gold_runtime_gate import EntryGate
    if not stopped(gold) or gold.get('WorkingDirectory')!=str(BASE_ROOT/release_name(previous['commit'])):
        raise PermissionError('stopped V2.3 predecessor required for provisioning')
    gate=EntryGate(previous['commit'],previous['manifest_sha256'],root=ROOT).observe()
    if gate['paused'] is not True:raise PermissionError('paused V2.3 predecessor required')
    # The candidate may not be materialized yet. Check the signed staged
    # package against the verified predecessor using the same storage proof.
    from gold_amendment_transition import verify_v23_storage
    from gold_release_registry import blob
    source=BASE_ROOT/release_name(previous['commit'])
    target=STAGING_ROOT/policy['commit']/'package'
    for name in ('demo_execution.py','execution_contract.py','strategy_control.py','live_tape.py','strategy_memory.py','operational_learning.py'):
        rel='research/gold_v23/'+name
        for root,binding in ((source,previous),(target,policy)):
            if blob(bounded(root/rel,2097152,trusted))!=binding['patch_blobs'].get(rel):
                raise PermissionError('V2.3 storage source binding differs: '+name)
        if name in ('strategy_memory.py','operational_learning.py') and previous['patch_blobs'][rel]!=policy['patch_blobs'][rel]:
            raise PermissionError('V2.3 persistent storage code differs: '+name)
    verify_v23_storage(source,target,policy,trust=trusted)
    return gate


def plan(commit,sequence,manifest):
    policy,review,files=inputs(commit,sequence,manifest)
    gold=unit_state(UNIT)
    previous=None
    allowed={str(BASE_ROOT/(policy['base_release'] if policy.get('version') in (3,4) else BASELINE)),
             str(BASE_ROOT/release_name(policy['commit']))}
    if policy.get('version')==4:
        if os.path.lexists(v23_namespace.DATA):
            # Never infer an upgrade source from a directory name alone.
            previous,_=v23_previous_binding(policy)
            allowed={str(BASE_ROOT/release_name(previous['commit']))}
        elif 'predecessor' in policy:
            raise PermissionError('signed upgrade requires existing V2.3 namespace')
    if gold.get('ControlPID')!='0' or gold.get('WorkingDirectory') not in allowed:
        raise PermissionError('recognized stable Gold runtime required')
    controls={name:unit_state(name) for name in UNITS}
    if any(state.get('ActiveState') not in ('inactive','failed') or
            (name.endswith('.service') and (state.get('MainPID')!='0' or state.get('ControlPID')!='0'))
            for name,state in controls.items()):
        raise PermissionError('operational backend must be inactive while provisioning')
    target=BASE_ROOT/release_name(policy['commit'])
    if os.path.lexists(target):verify_target(target,policy)
    dashboard=unit_state(DASHBOARD_UNIT)
    if (dashboard.get('LoadState')!='loaded' or dashboard.get('ControlPID')!='0'
            or Path(dashboard.get('WorkingDirectory','')).resolve(strict=True)!=DASHBOARD.parents[2]):
        raise PermissionError('recognized stable dashboard reader required')
    result=dict(version=1,admin_commit=commit,sequence=sequence,admin_manifest_sha256=manifest,
        gold_commit=policy['commit'],gold_manifest_sha256=policy['manifest_sha256'],
        review_sha256=review['review_sha256'],gold_service=gold,control_units=controls,
        target_present=target.exists(),files={str(path):dict(before=file_state(path),after_sha256=package._sha(raw)) for path,raw in files.items()},
        scope='gold_demo_operational_and_reporting_providers_only',trading_authorized=False,
        dashboard_service=dashboard)
    from gold_release_registry import v22_review_policy
    if v22_review_policy(policy):result['strategy_policy']=strategy_policy_state(policy)
    if policy.get('version')==4:
        if previous is None:
            result['v23_namespace']=v23_namespace.plan(policy,BASE_ROOT/policy['base_release'])
        else:
            source=BASE_ROOT/release_name(previous['commit'])
            result['v23_namespace']=v23_namespace.reuse_plan(policy,previous,source)
            gate=v23_upgrade_boundary(policy,previous,gold)
            result['v23_transition']=dict(
                integrity_base_commit=policy['base_composite_commit'],
                integrity_base_manifest=policy['base_manifest_sha256'],
                predecessor_commit=previous['commit'],
                predecessor_manifest=previous['manifest_sha256'],
                candidate_commit=policy['commit'],
                candidate_manifest=policy['manifest_sha256'],
                predecessor_gate=gate,
                backend_transition_ready=True)
    return result

def verify_target(target,policy):
    stage=STAGING_ROOT/policy['commit']
    verify_gold_package(BASE_ROOT/policy['base_release'],protected_directory(target),stage,policy)

def verify_gold_package(base,target,stage,policy):
    if policy.get('version') in (3,4):
        from gold_release_registry import verify_amendment_package
        return verify_amendment_package(base,target,policy)
    return verify_composite_package(base,target,stage/'recovery-review-manifest.json',policy)

def materialize(policy):
    target=BASE_ROOT/release_name(policy['commit'])
    if os.path.lexists(target):verify_target(target,policy);return
    protected_directory(BASE_ROOT)
    # Only signed source bytes are copied; there are no account data files.
    staging=Path(tempfile.mkdtemp(prefix='.gold-provision-',dir=BASE_ROOT))
    published=False
    try:
        source=STAGING_ROOT/policy['commit']/'package'
        for path in sorted(source.rglob('*')):
            dest=staging/path.relative_to(source)
            if path.is_dir():dest.mkdir(mode=0o755)
            else:
                raw=bounded(path,2*1024*1024);_private_write(dest,raw);dest.chmod(0o644)
                with dest.open('rb') as stream:os.fsync(stream.fileno())
        staging.chmod(0o755);verify_target(staging,policy)
        for path in sorted((p for p in staging.rglob('*') if p.is_dir()),reverse=True):_sync_dir(path)
        _sync_dir(staging)
        os.rename(staging,target);published=True;_sync_dir(BASE_ROOT)
        verify_target(target,policy)
    finally:
        if not published and staging.exists():shutil.rmtree(staging)

def apply(commit,sequence,manifest,expected_plan):
    # Also enforced here, so importing this function is not a console bypass.
    root_console();hex_value(expected_plan,64)
    with activation_lock():
        reviewed=plan(commit,sequence,manifest)
        if package._sha(canonical(reviewed))!=expected_plan:raise PermissionError('reviewed provisioning plan changed')
        policy,_,files=inputs(commit,sequence,manifest)
        previous=None
        if 'v23_transition' in reviewed:
            previous,_=v23_previous_binding(policy)
            if v23_upgrade_boundary(policy,previous,unit_state(UNIT))!=reviewed['v23_transition']['predecessor_gate']:
                raise PermissionError('predecessor gate changed after review')
        if not ROOT.exists():ROOT.mkdir(mode=0o755);ROOT.chmod(0o755)
        protected_directory(ROOT)
        if stat.S_IMODE(ROOT.stat().st_mode)!=0o755:raise PermissionError('reviewed traversable control directory required')
        history=ROOT/'provisioning';history.mkdir(mode=0o700,exist_ok=True);protected_directory(history)
        record=history/expected_plan;record.mkdir(mode=0o700) # Durable one-shot fence; never replay uncertain effects.
        _private_write(record/'plan.json',canonical(reviewed));_sync_dir(record);_sync_dir(history)
        backups={}
        for index,(path,raw) in enumerate(files.items()):
            before=reviewed['files'][str(path)]['before']
            if file_state(path)!=before:raise PermissionError('configuration changed before backup')
            name='before-'+str(index)
            if before is not None:_private_write(record/name,bounded(path,262144))
            backups[str(path)]=dict(file=name if before is not None else None,metadata=before)
        _private_write(record/'backups.json',canonical(backups))
        _sync_dir(record) # All affected configurations backed up before any replacement.
        materialize(policy)
        provision_strategy_policy(policy,reviewed.get('strategy_policy'))
        if policy.get('version')==4:
            if previous is None:
                v23_namespace.provision(policy,BASE_ROOT/policy['base_release'],BASE_ROOT/release_name(policy['commit']),reviewed['v23_namespace'],record)
            else:
                from gold_amendment_transition import verified_v23_predecessor
                verified=verified_v23_predecessor(policy,root=BASE_ROOT,registry_root=ROOT,
                    trust=trusted,directory=protected_directory)
                if verified!=previous:raise PermissionError('materialized predecessor verification changed')
                v23_namespace.preserve_existing(policy,previous,BASE_ROOT/release_name(previous['commit']),reviewed['v23_namespace'],record)
                if v23_upgrade_boundary(policy,previous,unit_state(UNIT))!=reviewed['v23_transition']['predecessor_gate']:
                    raise PermissionError('predecessor gate changed before publication')
        for path,raw in files.items():
            if file_state(path)!=reviewed['files'][str(path)]['before']:raise PermissionError('configuration changed before publication')
            if previous is not None and path==v23_namespace.CONFIG:
                # Configuration must already match; preserve the original file
                # identity, ACL and mode rather than replacing an equal file.
                if bounded(path,262144)!=raw:raise PermissionError('existing V2.3 configuration differs')
                continue
            protected_directory(path.parent)
            fd,name=tempfile.mkstemp(prefix='.gold-provision-',dir=path.parent)
            try:
                with os.fdopen(fd,'wb') as stream:
                    stream.write(raw);stream.flush()
                    if path==v23_namespace.CONFIG:
                        os.fchown(stream.fileno(),0,reviewed['v23_namespace']['group']);os.fchmod(stream.fileno(),0o640)
                    else:os.fchmod(stream.fileno(),0o644)
                    os.fsync(stream.fileno())
                os.replace(name,path);_sync_dir(path.parent)
            finally:
                if os.path.exists(name):os.unlink(name)
        if policy.get('version')==4:v23_namespace.verify_config_access(policy)
        for name,mode in (('operation.lock',0o600),):
            path=ROOT/name
            try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,mode)
            except FileExistsError:
                info=trusted(path).lstat()
                if info.st_nlink!=1:raise PermissionError('stable single-link operation lock required')
            else:
                try:os.fsync(fd)
                finally:os.close(fd)
        for name,mode in (('checkpoints',0o700),('gold-release-registry',0o700),('reporting-snapshots',0o755)):
            path=ROOT/name
            if not path.exists():path.mkdir(mode=mode);path.chmod(mode)
            protected_directory(path)
            if name=='reporting-snapshots' and stat.S_IMODE(path.stat().st_mode)!=mode:
                raise PermissionError('reviewed reporting directory permissions required')
        ledger=ROOT/'receipts.sqlite'
        if not os.path.lexists(ledger):
            from gold_control_backend import Backend
            fd=os.open(ledger,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
            os.close(fd)
            Backend(None,ledger).initialize()
        trusted(ledger)
        with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('SELECT request_id,fingerprint,action,binding,claimed_at,result FROM gold_control_claims LIMIT 0')
        _sync_dir(ROOT)
        Registry(ROOT).register(policy['commit'],policy['manifest_sha256'])
        for path,raw in files.items():
            if bounded(path,262144)!=raw:raise RuntimeError('provisioned file outcome unconfirmed')
        if unit_state(UNIT)!=reviewed['gold_service']:raise RuntimeError('Gold runtime changed; retain backups and investigate')
        if unit_state(DASHBOARD_UNIT)!=reviewed['dashboard_service']:raise RuntimeError('dashboard process changed during provisioning')
        if previous is not None:
            if v23_upgrade_boundary(policy,previous,unit_state(UNIT))!=reviewed['v23_transition']['predecessor_gate']:
                raise RuntimeError('predecessor gate changed during provisioning')
            if v23_namespace.reuse_plan(policy,previous,BASE_ROOT/release_name(previous['commit']))!=reviewed['v23_namespace']:
                raise RuntimeError('V2.3 namespace changed during provisioning')
        result=dict(status='files_provisioned',plan_sha256=expected_plan,engine_changed=False,
            daemon_started=False,dashboard_restarted=False,trading_authorized=False,execution_effect='operational_and_reporting_files_only')
        _private_write(record/'result.json',canonical(result));_sync_dir(record)
        return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation',choices=('plan','apply'))
    parser.add_argument('--admin-commit',required=True);parser.add_argument('--sequence',type=int,required=True)
    parser.add_argument('--admin-manifest-sha256',required=True);parser.add_argument('--plan-sha256')
    args=parser.parse_args()
    if args.operation=='plan':
        doc=plan(args.admin_commit,args.sequence,args.admin_manifest_sha256)
        result=dict(plan=doc,plan_sha256=package._sha(canonical(doc)),deployment_authorized=False)
    else:result=apply(args.admin_commit,args.sequence,args.admin_manifest_sha256,args.plan_sha256)
    print(json.dumps(result,sort_keys=True))

if __name__=='__main__':main()
