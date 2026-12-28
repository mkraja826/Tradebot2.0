"""Existing Gold control socket service; fixed protected providers, no CLI effects.

Only systemd socket activation is accepted. The root host controller remains
the sole request peer and its durable approved claim remains mandatory.
Loading this service neither stops Gold nor initializes a reporting session.
"""
import os
from pathlib import Path
import pwd
import socket
import json
import subprocess
import time
import sys

# Root read-only imports must not create files in the signed Gold tree.
sys.dont_write_bytecode=True

PROBE_CODE="""import sys,json,os
sys.path.insert(0,sys.argv[1])
sys.path.insert(1,sys.argv[2])
from gold_readonly_probe import probe
print(json.dumps(probe(dict(os.environ),sys.argv[3],current_flat_only=sys.argv[4]=="current"),sort_keys=True,allow_nan=False))
"""

def evidence_process(package_dir,source,env,owner,group,*,current_flat_only=False):
    """GET-only evidence uses the existing Gold interpreter and service UID.

    Root control never imports engine dependencies or instantiates a broker.
    Child diagnostics are deliberately not forwarded: they may contain private
    exchange errors. Credential values are passed only in the child environment.
    """
    from gold_runtime_gate import unique
    try:
        result=subprocess.run(['/usr/bin/python3','-I','-B','-c',PROBE_CODE,str(package_dir),
            str(Path(__file__).absolute().parent),str(source),'current' if current_flat_only else 'historical'],
            env=dict(env,PATH='/usr/bin:/bin',LANG='C'),user=owner,group=group,extra_groups=[],
            capture_output=True,timeout=50,check=False)
        if result.returncode or len(result.stdout)>32768:raise ValueError('invalid child result')
        doc=json.loads(result.stdout,object_pairs_hook=unique)
        if type(doc) is not dict:raise ValueError('invalid evidence')
        return doc
    except (OSError,ValueError,subprocess.SubprocessError):
        raise RuntimeError('Gold service-identity evidence unavailable') from None

def providers():
    if 'RECOVER_GOLD_STANDALONE' in os.environ:
        from gold_v42_control import provider
        return provider()
    from gold_release_registry import (Registry,OperationalReview,POLICY,BASE_ROOT,
        STAGING_ROOT,ADMIN_BINDING_POLICY,bounded,decode,current_exposure_policy,transition_prior)
    from gold_runtime_gate import EntryGate,ROOT
    from gold_control_backend import Backend,RuntimeAdapter,RuntimeObservation
    from gold_maintenance_boundary import maintenance,current_flat_evidence,flat_evidence,writable_handles
    from gold_reporting_session import ReportingSession
    from gold_readonly_adapter import ReadOnlyAdapter
    from gold_release_switch import unit_state,BASELINE,release_name
    from gold_operational_provision import verify_target
    from gold_maintenance_checkpoint import SOURCE
    if os.geteuid()!=0:raise PermissionError('root service required')
    p=decode(bounded(POLICY,65536));q=decode(bounded(ADMIN_BINDING_POLICY,4096))
    registry=Registry(ROOT)
    release=registry.inspect(p['commit'],p['manifest_sha256'])
    if any(release.get(k) is not True for k in ('integrity_verified','signature_verified','registered')):
        raise PermissionError('signed registered Gold package required')
    # This is the installed Admin bootstrap identity, not a caller-selected ref.
    build=decode(bounded(Path(__file__).with_name('BUILD-REVISION.json'),4096))
    if build!={'commit':q['admin_commit'],'source':'committed_git_objects'}:
        raise PermissionError('installed Admin source differs from signed policy')
    review=OperationalReview(p['commit'],p['manifest_sha256'],q['admin_commit'],q['admin_manifest_sha256'])
    review.inspect(p['base_manifest_sha256'])
    if any(n=='recover_trading' or n.startswith('recover_trading.') or n=='tradebot' or n.startswith('tradebot.') for n in sys.modules):
        raise PermissionError('Gold modules already imported')
    names=('RECOVER_GOLD_V2_ACCOUNT','RECOVER_BTC_ACCOUNT','RECOVER_MAIN_ACCOUNT',
           'RECOVER_GOLD_DEMO_KEY','RECOVER_GOLD_DEMO_SECRET','RECOVER_GOLD_V2_ALLOCATION',
           'RECOVER_BTC_DEMO_KEY') # Existing config checks distinct keys; no BTC client is created.
    env={k:os.environ[k] for k in names if k in os.environ}
    account=env.get('RECOVER_GOLD_V2_ACCOUNT','')
    service=pwd.getpwnam('recovertrading');owner=service.pw_uid
    gate=EntryGate(p['commit'],p['manifest_sha256'])
    runtime=RuntimeObservation(gate,account=account,owner=owner)
    def evidence(*,current_flat_only=False):
        # Refuse a changed on-disk package even when Python cached its modules.
        report=registry.inspect(p['commit'],p['manifest_sha256'])
        if any(report.get(k) is not True for k in ('integrity_verified','signature_verified','registered')):
            raise PermissionError('Gold evidence source no longer verified')
        # The staging envelope may remain private to root. Use the separately
        # verified, read-only materialized code that Gold's UID can traverse.
        target=BASE_ROOT/release_name(p['commit'])
        verify_target(target,p)
        return evidence_process(target,SOURCE,env,owner,service.pw_gid,current_flat_only=current_flat_only)
    current_only=current_exposure_policy(p)
    def boundary():
        def scan(source):
            if writable_handles(source):return True
            if p.get('version')==4 and 'predecessor' in p:
                from gold_maintenance_checkpoint import V23_SOURCE,V23_JOURNALS,validate_v23_source
                validate_v23_source(V23_SOURCE,owner)
                return writable_handles(V23_SOURCE,names=V23_JOURNALS)
            return False
        return maintenance(account=account,owner=owner,
            probe=lambda:evidence(current_flat_only=current_only),scan=scan,
            evidence_check=current_flat_evidence if current_only else flat_evidence)
    amendment=p if p.get('version') in (3,4) else None
    reporting=ReportingSession(runtime,evidence,amendment_policy=amendment)
    adapter=RuntimeAdapter(p['commit'],p['manifest_sha256'],account=account,owner=owner,
        maintenance=boundary,runtime=runtime,registry=registry,probe=evidence,review=review,reporting=reporting,amendment_policy=amendment,
        current_probe=(lambda:evidence(current_flat_only=True)) if current_only else None)
    readonly=ReadOnlyAdapter(p['commit'],p['manifest_sha256'],evidence)
    baseline=BASELINE if amendment is None else release_name(transition_prior(amendment)[0])
    backend=Backend(RoutedAdapter(adapter,readonly,lambda:unit_state().get('WorkingDirectory')==str(BASE_ROOT/baseline)),
                   gate.root/'receipts.sqlite')
    backend.reporting=reporting
    return backend

class RoutedAdapter:
    """Pre-cutover replay stays observation-only; mutations use existing adapter."""
    def __init__(self,runtime,readonly,baseline):
        self.runtime=runtime;self.readonly=readonly;self.baseline=baseline
    def observe(self,expected):
        if expected.get('action')=='gold_reconcile' and self.baseline():return self.readonly.observe(expected)
        return self.runtime.observe(expected)
    def exclusive(self,expected):return self.runtime.exclusive(expected)
    def apply(self,expected,**kw):return self.runtime.apply(expected,**kw)

def activated_socket():
    from gold_control_client import SOCKET,protected_socket
    if (os.geteuid()!=0 or os.environ.get('LISTEN_PID')!=str(os.getpid()) or os.environ.get('LISTEN_FDS')!='1'):
        raise PermissionError('exact systemd root socket activation required')
    protected_socket()
    sock=socket.socket(fileno=3)
    if (sock.family!=socket.AF_UNIX or sock.type!=socket.SOCK_STREAM
            or sock.getsockname()!=str(SOCKET) or sock.getsockopt(socket.SOL_SOCKET,socket.SO_ACCEPTCONN)!=1):
        sock.close();raise PermissionError('unexpected control listener')
    return sock

def main():
    import stat
    bootstrap=Path(__file__).absolute().parent
    if bootstrap!=Path('/opt/recover-admin-v2/bootstrap'):raise PermissionError('fixed installed bootstrap required')
    for path in (*reversed(bootstrap.parents),bootstrap):
        info=path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise PermissionError('protected installed bootstrap required')
    sys.path.insert(0,str(bootstrap))
    from gold_control_backend import serve_one
    # The console provisioner creates the protected ledger. Startup must not
    # silently initialize a missing database after journal loss or bad mounts.
    from vm_release import trusted
    from gold_runtime_gate import ROOT
    import sqlite3
    from contextlib import closing
    trusted(ROOT/'receipts.sqlite')
    with closing(sqlite3.connect((ROOT/'receipts.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('SELECT request_id,fingerprint,action,binding,claimed_at,result FROM gold_control_claims LIMIT 0')
    with activated_socket() as listener:
        backend=providers()
        serve_loop(listener,backend)

def serve_loop(listener,backend,*,clock=time.monotonic):
    from gold_control_backend import serve_one
    from gold_reporting_snapshot import publish
    due=0
    while True:
        if clock()>=due:
            try:
                if backend.reporting is not None:
                    publish(backend.reporting)
            except FileNotFoundError:pass # No epoch before an approved deployment.
            except Exception:print('Gold reporting refresh unavailable',file=sys.stderr)
            due=clock()+60
        listener.settimeout(max(.1,min(60,due-clock())))
        try:client,_=listener.accept()
        except socket.timeout:continue
        with client:
            try:serve_one(client,backend)
            except (BrokenPipeError,ConnectionResetError,TimeoutError):pass

if __name__=='__main__':main()
