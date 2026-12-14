"""Gold backend request boundary and fixed operational adapters.

The host controller has already persisted its authenticated one-shot claim.
A separately reviewed adapter must derive state and hold a writer/control
boundary through the final recheck and effect. No caller-supplied proof flags.
"""
import json
import hashlib
import socket
import sqlite3
import struct
import time
import os
import re
import stat
from pathlib import Path
from contextlib import closing,contextmanager
from gold_control_client import CHECKS,MUTATIONS,EFFECTS,binding,hex_value,unique,checks_for
from vm_release import trusted

HOST_LEDGER=Path("/var/lib/recover-admin-host/receipts.sqlite")


def amendment_prior(policy):
    """Use the signed transition predecessor, not the package integrity base."""
    from gold_release_registry import transition_prior
    return transition_prior(policy)

def flock_writers(info,proc=Path('/proc')):
    key=(os.major(info.st_dev),os.minor(info.st_dev),info.st_ino);holders=[]
    for line in (Path(proc)/'locks').read_text().splitlines():
        row=line.split()
        if len(row)<6 or row[1:4]!=['FLOCK','ADVISORY','WRITE']:continue
        parts=row[5].split(':')
        if len(parts)==3 and (int(parts[0],16),int(parts[1],16),int(parts[2]))==key:holders.append(row[4])
    return holders


class RuntimeObservation:
    """Read fixed Gold runtime identity and kernel ownership; never control it.

    Source signatures/review and authenticated broker reconciliation are
    separate prerequisites. A passing observation does not prove either.
    """
    def __init__(self,gate,*,account,owner,source=None,releases=None,locks=None,
                 proc=Path('/proc'),call=None,clock=time.time):
        from gold_release_switch import RELEASES,systemctl
        from gold_maintenance_boundary import LOCK_ROOT
        from gold_maintenance_checkpoint import SOURCE
        if type(account) is not str or not re.fullmatch('[1-9][0-9]*',account):raise ValueError('exact account required')
        if type(owner) is not int or owner<0:raise ValueError('runtime owner required')
        self.gate=gate;self.account=account;self.owner=owner
        self.source=Path(SOURCE if source is None else source)
        self.releases=Path(RELEASES if releases is None else releases)
        self.locks=Path(LOCK_ROOT if locks is None else locks);self.proc=Path(proc)
        self.call=systemctl if call is None else call;self.clock=clock

    def start_ticks(self,pid):
        raw=(self.proc/str(pid)/'stat').read_text()
        # comm may contain spaces and parentheses; fields after its final ')'
        # start at Linux stat field 3, with starttime at field 22.
        tail=raw[raw.rfind(')')+1:].split()
        if len(tail)<20 or not tail[19].isdigit():raise ValueError('runtime start identity unavailable')
        return int(tail[19])

    def locked_gate(self):
        """Read gate policy only with this process's actual exclusive flock."""
        fd=self.gate._open('entry.lock')
        try:
            if flock_writers(os.fstat(fd))!=[str(os.getpid())]:
                raise PermissionError('exclusive entry gate is not held')
            policy=self.gate._read()
            return dict(paused=policy['paused'],generation=policy['generation'],state_digest=digest(policy))
        finally:os.close(fd)

    def inspect(self):return self._inspect(self.gate.observe)
    def inspect_locked(self):return self._inspect(self.locked_gate)

    def operating_window(self):
        """Reuse existing calendar after Registry verification by the adapter.

        Compile read-only bytes rather than SourceFileLoader, which would let
        this privileged observer create unlisted __pycache__ release files.
        """
        from gold_release_switch import release_name
        path=self.releases/release_name(self.gate.commit)/'recover_trading/gold_v2_entry_hours.py'
        raw=path.read_bytes()
        if len(raw)>65536:raise ValueError('bounded entry calendar required')
        namespace={'__name__':'_recover_gold_entry_hours','__file__':str(path)}
        exec(compile(raw,str(path),'exec'),namespace)
        return namespace['entry_pause_reason'](int(self.clock())) is None

    def _inspect(self,gate_reader):
        from gold_release_switch import unit_state,release_name,runtime_argv
        before=unit_state(self.call);pid=before.get('MainPID','')
        target=self.releases/release_name(self.gate.commit)
        if (before.get('ActiveState')!='active' or before.get('SubState')!='running'
                or not pid.isascii() or not pid.isdigit() or int(pid)<=0
                or before.get('ControlPID')!='0' or before.get('NeedDaemonReload')!='no'
                or before.get('WorkingDirectory')!=str(target)):
            raise PermissionError('exact active Gold candidate required')
        started=self.start_ticks(pid);process=self.proc/pid
        if (process/'cwd').resolve(strict=True)!=target.resolve(strict=True):raise PermissionError('runtime cwd mismatch')
        expected=list(runtime_argv(self.gate.commit,self.gate.manifest))
        args=(process/'cmdline').read_bytes().split(b'\0')
        if args[-1:]==[b'']:args.pop()
        if args!=[s.encode() for s in expected]:raise PermissionError('runtime argv mismatch')
        # Check only this non-secret operational setting; never return or log
        # the process environment (which also contains private credentials).
        if b'PYTHONDONTWRITEBYTECODE=1' not in (process/'environ').read_bytes().split(b'\0'):
            raise PermissionError('immutable release bytecode policy missing')
        declared=re.findall(r'argv\[\]=([^;{}]+?)\s*;',before.get('ExecStart',''))
        if declared!=[' '.join(expected)]:raise PermissionError('runtime unit argv mismatch')
        uids=[line.split()[1:] for line in (process/'status').read_text().splitlines() if line.startswith('Uid:')]
        if uids!=[[str(self.owner)]*4]:raise PermissionError('runtime owner mismatch')
        directory=self.locks.lstat();lock=self.locks/('gold-'+self.account+'.lock');info=lock.lstat()
        if (self.locks.resolve()!=self.locks or not stat.S_ISDIR(directory.st_mode)
                or directory.st_uid!=self.owner or directory.st_mode&0o077
                or not stat.S_ISREG(info.st_mode) or info.st_uid!=self.owner or info.st_nlink!=1 or info.st_mode&0o022):
            raise PermissionError('owner lock identity mismatch')
        if flock_writers(info,self.proc)!=[pid]:raise PermissionError('exclusive runtime owner lock unverified')
        gate=gate_reader()
        fd=os.open(self.source/'mark_execution_status.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,'rb') as stream:
            metadata=os.fstat(stream.fileno())
            if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid!=self.owner
                    or metadata.st_nlink!=1 or metadata.st_mode&0o022):raise PermissionError('runtime report owner mismatch')
            raw=stream.read(65537)
        if len(raw)>65536:raise ValueError('runtime report too large')
        boots=[int(line.split()[1]) for line in (self.proc/'stat').read_text().splitlines() if line.startswith('btime ')]
        if len(boots)!=1:raise ValueError('process boot epoch unavailable')
        # btime is truncated to seconds and starttime to clock ticks. Demand
        # a report written AFTER the upper bound, not a fresh-looking file
        # inherited from the preceding service process.
        start_upper_ns=boots[0]*10**9+(started+1)*10**9//os.sysconf('SC_CLK_TCK')+10**9
        if metadata.st_mtime_ns<=start_upper_ns:raise PermissionError('report predates this runtime')
        report=json.loads(raw,object_pairs_hook=unique);at=report.get('timestamp')
        controller=report.get('controller');errors=report.get('errors')
        if (report.get('symbol')!='XAUTUSD' or report.get('mode')!='demo_mark_execution'
                or report.get('execution_enabled') is not True or type(at) is not int or not 0<=int(self.clock())-at<=30
                or type(controller) is not dict or type(controller.get('status')) is not str
                or not 1<=len(controller['status'])<=128 or type(errors) is not dict or errors):
            raise PermissionError('runtime report stale or unverified')
        if self.start_ticks(pid)!=started or unit_state(self.call)!=before or gate_reader()!=gate:
            raise PermissionError('runtime identity changed during observation')
        return dict(process_id=int(pid),process_start_ticks=started,gate=gate,
                    controller_status=controller['status'],runtime_identity_verified=True,
                    signature_verified=False,reconciliation_verified=False,execution_effect='none')


def verified_checkpoint(ledger,destination,source,commit,manifest,*,trust=trusted,require_source_match=True,
                        v23_source=None,v23_scope=None):
    """Verify the last durable checkpoint receipt without re-copying its data.

    The receipt pins the manifest hash; the manifest pins source and copied
    file identities recorded after independent hashing, fsync and quick_check.
    All retained files must still be protected and unchanged. This grants no
    restoration authority and never treats an incomplete claim as success.
    """
    from gold_maintenance_checkpoint import identity,checkpoint_paths
    from gold_release_registry import bounded,decode,sha
    if (v23_source is None)!=(v23_scope is None):raise ValueError('complete V2.3 checkpoint scope required')
    paths=checkpoint_paths(source,v23_source)
    path=trust(Path(ledger))
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        row=db.execute("SELECT request_id,fingerprint,result FROM gold_control_claims WHERE action='gold_checkpoint' ORDER BY claimed_at DESC,rowid DESC LIMIT 1").fetchone()
    if not row or row[2] is None:raise PermissionError('last checkpoint outcome unverified')
    rid=hex_value(row[0],64);fp=hex_value(row[1],64);receipt=decode(row[2])
    expected=dict(binding('gold_checkpoint',commit,manifest),request_id=rid,fingerprint=fp,
                  status='succeeded',execution_effect=EFFECTS['gold_checkpoint'],postcondition_verified=True)
    if (type(receipt) is not dict or set(receipt)!=set(expected)|{'state_digest','checkpoint_manifest_sha256'}
            or any(type(receipt.get(k)) is not type(v) or receipt[k]!=v for k,v in expected.items())):
        raise PermissionError('checkpoint receipt mismatch')
    hex_value(receipt['state_digest'],64)
    wanted=hex_value(receipt.get('checkpoint_manifest_sha256'),64)
    root=Path(destination)/rid;raw=bounded(root/'manifest.json',65536,trust)
    if sha(raw)!=wanted:raise PermissionError('checkpoint manifest changed')
    doc=decode(raw)
    scope=dict(version=2 if v23_source is not None else 1,symbol='XAUTUSD',environment='demo',request_id=rid,commit_sha=commit,
        manifest_sha256=manifest,source_unchanged=True,integrity_verified=True,
        restoration_authorized=False,deployment_authorized=False,
        logical_cross_database_consistency_verified=False)
    if v23_scope is not None:scope['v23_scope_sha256']=digest(v23_scope)
    if type(doc) is not dict or any(type(doc.get(k)) is not type(v) or doc[k]!=v for k,v in scope.items()):
        raise PermissionError('checkpoint scope mismatch')
    for field in ('source_identity','checkpoint_identity'):
        if type(doc.get(field)) is not dict or set(doc[field])!=set(paths):
            raise ValueError('checkpoint identities unavailable')
    files=doc.get('files')
    if (type(files) is not list or len(files)!=len(paths) or any(type(r) is not dict for r in files)
            or {r.get('file') for r in files}!=set(paths)):
        raise ValueError('checkpoint inventory mismatch')
    for item in files:
        name=item['file'];hex_value(item.get('sha256'),64)
        copied=trust(root/name)
        if (type(item.get('bytes')) is not int or item['bytes']<0
                or copied.stat().st_size!=item['bytes']
                or list(identity(copied))!=doc['checkpoint_identity'][name]):
            raise PermissionError('checkpoint file changed')
    same=all(list(identity(path))==doc['source_identity'][n] for n,path in paths.items())
    if require_source_match and not same:raise PermissionError('source changed after checkpoint')
    return dict(checkpoint_request_id=rid,checkpoint_manifest_sha256=wanted,
                source_unchanged=same,integrity_verified=True,restoration_authorized=False)


class MaintenanceAdapter:
    """Existing stopped-runtime checkpoint path, composed into Backend.

    The provisioner supplies the existing authenticated GET-only probe and
    maintenance context. No transport input can select an account, path,
    command or verification flag. Other effects stay denied until their
    reviewed operational components are integrated.
    """
    def __init__(self,commit,manifest,*,account,owner,maintenance,source=None,destination=None,clock=time.time):
        from gold_maintenance_checkpoint import SOURCE,DESTINATION
        self.commit=hex_value(commit,40);self.manifest=hex_value(manifest,64)
        if type(account) is not str or not account.isascii() or not account.isdigit() or account.startswith('0'):
            raise ValueError('exact account required')
        if type(owner) is not int or owner<0:raise ValueError('journal owner required')
        self.account=account;self.owner=owner;self.maintenance=maintenance
        self.source=Path(SOURCE if source is None else source)
        self.destination=Path(DESTINATION if destination is None else destination)
        self.clock=clock;self.guard=None

    def scope(self,expected):
        if expected!=binding(expected.get('action'),self.commit,self.manifest):
            raise PermissionError('unprovisioned Gold release')

    def v23_checkpoint_scope(self):
        p=getattr(self,'amendment_policy',None)
        if p is None or p.get('version')!=4 or 'predecessor' not in p:return {}
        from gold_maintenance_checkpoint import V23_SOURCE
        cfg=p['operating_configuration']
        if cfg['account_id']!=self.account:raise PermissionError('V2.3 checkpoint account mismatch')
        return dict(v23_source=V23_SOURCE,v23_scope=dict(account_id=self.account,
            product_id=cfg['product_id'],environment='delta_india_demo',symbol='XAUTUSD'))

    def journals(self):
        """Structural ownership/linkage; never claim an episode was repaired."""
        from gold_maintenance_checkpoint import validate_source,identity,JOURNALS
        validate_source(self.source,self.owner)
        with closing(sqlite3.connect((self.source/'episodes.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)) as ep, closing(sqlite3.connect((self.source/'orders.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)) as orders:
            for db in (ep,orders):
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                if db.execute('SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1').fetchall()!=[(self.account,)]:
                    raise PermissionError('journal ownership mismatch')
            if ep.execute('SELECT 1 FROM gold_v2_episode_observations o LEFT JOIN gold_v2_episodes e ON e.client_id=o.client_id WHERE e.client_id IS NULL LIMIT 1').fetchone():
                raise ValueError('orphan episode observation')
            rows=ep.execute('SELECT client_id,seed FROM gold_v2_episodes LIMIT 10001').fetchall()
            if not 1<=len(rows)<=10000:raise ValueError('bounded owned history required')
            for cid,raw in rows:
                seed=json.loads(raw)
                if seed.get('account_id')!=self.account or seed.get('client_id')!=cid or seed.get('symbol')!='XAUTUSD':
                    raise PermissionError('episode scope mismatch')
                row=orders.execute('SELECT symbol,status,detail FROM orders WHERE client_id=?',(cid,)).fetchone()
                if not row or row[:2]!=('XAUTUSD','acknowledged') or json.loads(row[2]).get('id') is None:
                    raise ValueError('entry journal linkage unavailable')
        result={n:identity(self.source/n) for n in JOURNALS}
        extra=self.v23_checkpoint_scope()
        if extra:
            from gold_maintenance_checkpoint import validate_v23_source,V23_JOURNALS,v23_scope_check
            root=extra['v23_source'];validate_v23_source(root,self.owner)
            for name in V23_JOURNALS:
                path=root/name
                with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
                    db.execute('PRAGMA query_only=ON')
                    v23_scope_check(db,name,self.account,extra['v23_scope']['product_id'])
                result[name]=identity(path)
        return result

    @contextmanager
    def held(self):
        if self.guard is not None:
            yield self.guard
        else:
            with self.maintenance() as guard:
                yield guard

    def maintenance_evidence(self,raw):
        from gold_maintenance_boundary import flat_evidence,current_flat_evidence
        from gold_release_registry import current_exposure_policy
        if current_exposure_policy(getattr(self,'amendment_policy',None)):
            return current_flat_evidence(raw,self.clock)
        return flat_evidence(raw,self.clock)

    def observe(self,expected):
        self.scope(expected)
        if expected['action']!='gold_checkpoint':raise PermissionError('effect integration incomplete')
        with self.held() as guard:
            # The maintenance context already obtained a fresh authenticated
            # observation while holding the real owner lock. Reuse that exact
            # proof for this observation, not a second/fourth history fetch.
            before=self.journals();raw=getattr(guard,'evidence',None)
            if not self.maintenance_evidence(raw):raise PermissionError('authenticated maintenance evidence required')
            evidence=hex_value(raw.get('broker_evidence_digest'),64)
            local=getattr(guard,'local_check',None)
            if (before!=self.journals() or not callable(local) or local() is not True
                    or not self.maintenance_evidence(raw)):
                raise PermissionError('journal state changed')
            return dict(checks={k:True for k in CHECKS['gold_checkpoint']},
                        evidence_digest=digest(dict(journals=before,broker_evidence=evidence,
                            account=self.account,commit=self.commit,manifest=self.manifest)))

    @contextmanager
    def exclusive(self,expected):
        self.scope(expected)
        if expected['action']!='gold_checkpoint' or self.guard is not None:
            raise PermissionError('unsupported or nested effect')
        with self.maintenance() as guard:
            self.guard=guard
            try:yield
            finally:self.guard=None

    def apply(self,expected,*,state_digest,request_id,fingerprint):
        from gold_maintenance_checkpoint import checkpoint
        self.scope(expected);hex_value(state_digest,64);hex_value(fingerprint,64)
        if expected['action']!='gold_checkpoint' or self.guard is None:
            raise PermissionError('held checkpoint boundary required')
        extra=self.v23_checkpoint_scope()
        options={} if not extra else dict(v23_source=extra['v23_source'],product_id=extra['v23_scope']['product_id'])
        result=checkpoint(request_id=request_id,commit_sha=self.commit,manifest_sha256=self.manifest,
            maintenance=self.held,account=self.account,owner=self.owner,source=self.source,destination=self.destination,**options)
        if result.get('integrity_verified') is not True or result.get('checkpoint_id')!=request_id:
            raise RuntimeError('checkpoint outcome unconfirmed')
        return dict(execution_effect=EFFECTS['gold_checkpoint'],postcondition_verified=True,
                    checkpoint_manifest_sha256=hex_value(result.get('checkpoint_manifest_sha256'),64))


class RuntimeAdapter(MaintenanceAdapter):
    """Existing Backend's live entry gate controls, preserving management.

    Dependencies are root-provisioned components, never tool arguments. The
    actual entry gate performs its final CAS under the entry-dispatch lock.
    Resume additionally requires the protected review/reporting providers.
    Release actions require reviewed stopped/paused preconditions and retain
    the entry pause through startup, reconciliation and reporting initialization.
    """
    def __init__(self,*args,runtime,registry,probe,review=None,reporting=None,ledger=None,
                 unit_dir=None,release_trust=trusted,release_directory=None,startup_seconds=90,amendment_policy=None,current_probe=None,**kw):
        super().__init__(*args,**kw)
        from gold_release_switch import UNIT_DIR
        from gold_release_registry import protected_directory
        self.runtime=runtime;self.registry=registry;self.probe=probe;self.current_probe=current_probe
        self.review=review;self.reporting=reporting
        self.amendment_policy=None
        if amendment_policy is not None:
            from gold_release_registry import validate_policy
            policy=validate_policy(amendment_policy,self.commit,self.manifest)
            if policy['version'] not in (3,4):raise PermissionError('exact amendment policy required')
            self.amendment_policy=dict(policy)
        self.ledger=runtime.gate.root/'receipts.sqlite' if ledger is None else Path(ledger)
        self.unit_dir=Path(UNIT_DIR if unit_dir is None else unit_dir)
        self.release_trust=release_trust
        self.release_directory=protected_directory if release_directory is None else release_directory
        if type(startup_seconds) is not int or not 1<=startup_seconds<=120:raise ValueError('bounded startup required')
        self.startup_seconds=startup_seconds
        self.operation=None;self.capture=None;self.operation_inode=None
        if (runtime.account!=self.account or runtime.owner!=self.owner
                or runtime.gate.commit!=self.commit or runtime.gate.manifest!=self.manifest):
            raise PermissionError('runtime configuration scope mismatch')

    def release_report(self):
        release=self.registry.inspect(self.commit,self.manifest)
        if (type(release) is not dict or any(release.get(k) is not True for k in
                ('integrity_verified','signature_verified','registered'))
                or release.get('symbol')!='XAUTUSD' or release.get('environment')!='demo'
                or release.get('commit_sha')!=self.commit or release.get('manifest_sha256')!=self.manifest):
            raise PermissionError('signed registered Gold release required')
        hex_value(release.get('base_manifest_sha256'),64)
        return release

    def amendment_pair_preflight(self,policy):
        """Verify the exact prior and candidate inventories without mutation."""
        from gold_amendment_transition import verify_pair,verified_v23_predecessor
        release=self.release_report()
        pair=verify_pair(root=self.runtime.releases,policy=policy,report=release,
            trust=self.release_trust,directory=self.release_directory)
        if policy.get('version')==4 and 'predecessor' in policy:
            from gold_release_switch import release_name
            prior=verified_v23_predecessor(policy,root=self.runtime.releases,
                registry_root=self.ledger.parent,trust=self.release_trust,directory=self.release_directory)
            if (prior['commit'],prior['manifest_sha256'])!=amendment_prior(policy):
                raise PermissionError('verified predecessor identity differs')
            pair=dict(pair,prior_release=release_name(prior['commit']),
                predecessor_manifest_sha256=prior['manifest_sha256'])
        return pair

    def review_report(self,release):
        if self.review is None:raise PermissionError('independent operational review required')
        report=self.review.inspect(release['base_manifest_sha256'])
        if (type(report) is not dict or report.get('independent_review_verified') is not True
                or report.get('deployment_authorized') is not False or report.get('execution_effect')!='none'):
            raise PermissionError('independent operational review unverified')
        hex_value(report.get('review_sha256'),64)
        return report

    def journal_compatible(self):
        policy=getattr(self,'amendment_policy',None)
        if policy is not None:
            return self.amendment_pair_preflight(policy)['journal_compatible'] is True
        import ast
        from gold_release_switch import BASELINE,release_name
        from gold_release_registry import bounded
        classes=[]
        for release in (BASELINE,release_name(self.commit)):
            path=self.runtime.releases/release/'recover_trading/gold_v2_episode.py'
            tree=ast.parse(bounded(path,2*1024*1024,self.release_trust))
            nodes=[n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='EpisodeJournal']
            if len(nodes)!=1:raise ValueError('exact episode journal class required')
            classes.append(ast.dump(nodes[0],include_attributes=False))
        if classes[0]!=classes[1]:raise PermissionError('code-only journal compatibility not established')
        return True

    def selector_state(self):
        from gold_release_switch import unit_state,BASELINE,release_name,read_selector,render,SELECTOR,PYTHON,BASE_ARGS,runtime_argv
        from gold_release_registry import sha
        state=unit_state(self.runtime.call);directory=state.get('WorkingDirectory')
        policy=getattr(self,'amendment_policy',None)
        baseline=BASELINE if policy is None else release_name(amendment_prior(policy)[0])
        names=[n for n in (baseline,release_name(self.commit)) if directory==str(self.runtime.releases/n)]
        if len(names)!=1:raise PermissionError('unrecognized Gold selector')
        name=names[0];raw,_=read_selector(self.unit_dir/SELECTOR,self.release_trust)
        commit,manifest=self.commit,self.manifest
        if policy is not None and name==baseline:
            commit,manifest=amendment_prior(policy)
        if raw!=render(self.runtime.releases,name,commit,manifest):raise PermissionError('selector bytes mismatch')
        args=(PYTHON,*BASE_ARGS) if name==BASELINE else runtime_argv(commit,manifest)
        if re.findall(r'argv\[\]=([^;{}]+?)\s*;',state.get('ExecStart',''))!=[' '.join(args)]:
            raise PermissionError('effective selector argv mismatch')
        return state,name,sha(raw)

    def verify_target(self,target,name,commit,manifest):
        from gold_release_switch import BASELINE,release_name
        from gold_release_registry import bounded,decode,sha,source_path
        policy=getattr(self,'amendment_policy',None)
        if policy is not None:
            allowed={amendment_prior(policy),
                     (self.commit,self.manifest)}
            if ((commit,manifest) not in allowed or name!=release_name(commit)
                or Path(target)!=self.runtime.releases/name):
                raise PermissionError('exact amendment target binding required')
            pair=self.amendment_pair_preflight(policy)
            if pair['journal_compatible'] is not True:
                raise PermissionError('amendment pair unverified')
            return True
        if commit!=self.commit or manifest!=self.manifest:raise PermissionError('target binding mismatch')
        report=self.release_report();target=Path(target)
        if name not in (BASELINE,release_name(commit)) or target!=self.runtime.releases/name:
            raise PermissionError('fixed target release required')
        self.release_directory(target)
        filename='management-window-manifest.json' if name==BASELINE else 'composite-review-manifest.json'
        raw=bounded(target/filename,65536,self.release_trust)
        if sha(raw)!=(report['base_manifest_sha256'] if name==BASELINE else manifest):
            raise PermissionError('installed target manifest mismatch')
        doc=decode(raw);files=doc.get('sha256')
        if type(files) is not dict or not 1<=len(files)<=512:raise ValueError('bounded target inventory required')
        for path,value in files.items():
            path=source_path(path)
            if sha(bounded(target/path,2*1024*1024,self.release_trust))!=hex_value(value,64):
                raise PermissionError('installed target file mismatch')
        if name!=BASELINE:
            actual=set()
            for path in target.rglob('*'):
                if path.is_symlink():raise PermissionError('target symlink forbidden')
                if path.is_file():actual.add(path.relative_to(target).as_posix())
                elif not path.is_dir():raise PermissionError('unexpected target file type')
            if actual!=set(files)|{filename}:raise PermissionError('unlisted target file')
        return True

    def verify_started(self,pid,target,commit,manifest):
        from gold_release_switch import release_name
        if (target!=self.runtime.releases/release_name(self.commit) or commit!=self.commit or manifest!=self.manifest):
            return False
        end=time.monotonic()+self.startup_seconds
        while True:
            try:
                observed=self.runtime.inspect_locked()
                if observed['process_id']==pid and observed['gate']['paused'] is True:return True
            except (OSError,ValueError,RuntimeError,TypeError,KeyError):pass
            if time.monotonic()>=end:return False
            time.sleep(min(.25,max(0,end-time.monotonic())))

    def apply_release(self,expected,*,state_digest,request_id,fingerprint):
        if getattr(self,'amendment_policy',None) is not None:
            return self.apply_amendment_release(expected,state_digest=state_digest,
                request_id=request_id,fingerprint=fingerprint)
        from gold_release_switch import select,prepare_paused_gate,start_paused,BASELINE,release_name,stopped
        import fcntl
        hex_value(request_id,64);hex_value(fingerprint,64);hex_value(state_digest,64)
        self.check_operation(expected)
        if self.capture is None or self.capture['state_digest']!=state_digest:
            raise PermissionError('fresh held release observation required')
        planned=self.capture;current=self.release_capture(expected)
        raw={k:current[k] for k in ('checks','evidence_digest')}
        if digest(dict(expected,**raw))!=state_digest:raise PermissionError('release state changed')
        action=expected['action'];gate=self.runtime.gate
        if action=='gold_release_deploy':
            if planned['mode']!='finish_paused':
                prepare_paused_gate(gate,maintenance=self.held)
                if planned['mode']=='select_and_start':
                    select(commit=self.commit,manifest=self.manifest,expected_selector_sha256=planned['selector_sha256'],
                        direction='deploy',maintenance=self.held,verify_release=self.verify_target,
                        root=self.runtime.releases,unit_dir=self.unit_dir,call=self.runtime.call,
                        trust=self.release_trust,directory=self.release_directory)
                elif planned['mode']!='start_selected':raise PermissionError('unsupported deployment source')
                # Do not retain the owner lock while the new runtime must
                # acquire that same lock itself.
                start_paused(gate=gate,verify_release=self.verify_target,maintenance=self.held,
                    verify_runtime=self.verify_started,root=self.runtime.releases,call=self.runtime.call)
            with gate._locked(fcntl.LOCK_EX):
                capture=self.live_capture(binding('gold_postdeploy_verify',self.commit,self.manifest),
                                          inspector=self.runtime.inspect_locked)
                account=capture['account']
                if (not all(capture['checks'].values()) or account['outstanding_episodes']!=0
                        or account['position_state']!='flat' or capture['runtime']['gate']['paused'] is not True):
                    raise RuntimeError('started runtime is not independently reconciled')
                try:session=self.reporting.inspect()
                except FileNotFoundError:session=None
                if type(session) is not dict or session.get('initialized') is not True:
                    self.reporting.initialize(request_id=request_id,
                        fingerprint=fingerprint,state_digest=state_digest,
                        checkpoint_manifest_sha256=planned['checkpoint']['checkpoint_manifest_sha256'])
                    session=self.reporting.inspect()
                wanted=dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=self.commit,
                    manifest_sha256=self.manifest,account_identity_sha256=hashlib.sha256(self.account.encode()).hexdigest(),
                    trading_authorized=False,execution_effect='none')
                if type(session) is not dict or any(type(session.get(k)) is not type(v) or session[k]!=v for k,v in wanted.items()):
                    raise RuntimeError('fresh reporting initialization unverified')
                hex_value(session.get('reporting_digest'),64)
            if self.runtime.inspect()['gate']['paused'] is not True:raise RuntimeError('deployment entry pause unverified')
            self.check_operation(expected)
            return dict(execution_effect=EFFECTS[action],postcondition_verified=True)
        if action!='gold_release_rollback':raise PermissionError('unsupported release effect')
        if planned['mode']=='select_baseline':
            select(commit=self.commit,manifest=self.manifest,expected_selector_sha256=planned['selector_sha256'],
                direction='rollback',maintenance=self.held,verify_release=self.verify_target,
                root=self.runtime.releases,unit_dir=self.unit_dir,call=self.runtime.call,
                trust=self.release_trust,directory=self.release_directory)
        elif planned['mode']!='already_baseline':raise PermissionError('unsupported rollback source')
        state,name,_=self.selector_state()
        if name!=BASELINE or not stopped(state) or self.verify_target(self.runtime.releases/BASELINE,BASELINE,self.commit,self.manifest) is not True:
            raise RuntimeError('code-only rollback postcondition unverified')
        self.check_operation(expected)
        return dict(execution_effect=EFFECTS[action],postcondition_verified=True)

    def amendment_stopped_preflight(self,expected,*,capture=False):
        """Read-only evidence rehearsal for a narrowly provisioned amendment.

        Requires the same signed registry, independent review, held stopped
        account boundary, durable checkpoint and original reporting epoch.
        Not an operational observation endpoint and never grants permission
        to perform a deployment, rollback or entry resume.
        """
        from gold_release_switch import release_name,stopped
        from gold_maintenance_boundary import flat_evidence
        from gold_runtime_gate import EntryGate
        self.scope(expected)
        policy=self.amendment_policy
        if policy is None or expected['action'] not in ('gold_release_deploy','gold_release_rollback'):
            raise PermissionError('amendment release preflight required')
        action=expected['action']
        release=self.release_report()
        review=self.review_report(release)
        prior=amendment_prior(policy)
        candidate=(self.commit,self.manifest)
        source=prior if action=='gold_release_deploy' else candidate
        target=candidate if action=='gold_release_deploy' else prior
        with self.held() as guard:
            before=self.journals()
            state,name,selector=self.selector_state()
            if not stopped(state) or name not in (release_name(source[0]),release_name(target[0])):
                raise PermissionError('exact stopped amendment source required')
            selected_target=name==release_name(target[0])
            gate_scope=target if selected_target else source
            raw=getattr(guard,'evidence',None)
            if not self.maintenance_evidence(raw):
                raise PermissionError('fresh authenticated flat evidence required')
            broker=hex_value(raw.get('broker_evidence_digest'),64)
            pair=self.amendment_pair_preflight(policy)
            if pair.get('journal_compatible') is not True:
                raise PermissionError('journal compatibility unverified')
            # A new checkpoint bound to the amendment is required in both
            # directions; never substitute a previous release's receipt.
            checkpoint=verified_checkpoint(self.ledger,self.destination,self.source,
                self.commit,self.manifest,trust=self.release_trust,require_source_match=True,
                **MaintenanceAdapter.v23_checkpoint_scope(self))
            gate=self.runtime.gate
            old_gate=EntryGate(*gate_scope,root=gate.root,owner=gate.owner,trust_root=gate.trust_root)
            observed=old_gate.observe()
            if observed['paused'] is not True:
                raise PermissionError('source entry gate must be paused')
            from gold_reporting_session import reporting_origin
            session=self.reporting.inspect()
            origin=reporting_origin(policy)
            wanted=dict(initialized=True,symbol='XAUTUSD',environment='demo',
                commit_sha=self.commit,manifest_sha256=self.manifest,
                account_identity_sha256=hashlib.sha256(self.account.encode()).hexdigest(),
                epoch_origin_commit=origin[0],epoch_origin_manifest=origin[1],
                epoch_preserved=True,trading_authorized=False,execution_effect='none')
            if (type(session) is not dict or
                any(type(session.get(k)) is not type(v) or session[k]!=v for k,v in wanted.items())):
                raise PermissionError('original reporting epoch unverified')
            reporting=hex_value(session.get('reporting_digest'),64)
            if (type(session.get('reporting_start_utc')) is not int or
                not 0<session['reporting_start_utc']<=int(self.clock())):
                raise PermissionError('reporting epoch cutoff unverified')
            if (before!=self.journals() or guard.local_check() is not True or
                self.selector_state()!=(state,name,selector) or old_gate.observe()!=observed or
                self.reporting.inspect()!=session or not self.maintenance_evidence(raw)):
                raise PermissionError('amendment preflight state changed')
            mode='target_selected' if selected_target else 'switch_pair'
            evidence=digest(dict(source=before,broker=broker,selector=selector,unit=state,gate=observed,mode=mode,
                review=review['review_sha256'],checkpoint=checkpoint['checkpoint_manifest_sha256'],
                reporting=reporting,reporting_start_utc=session['reporting_start_utc'],
                source_release=source[0],source_manifest=source[1],target_release=target[0],
                target_manifest=target[1],action=action))
            if capture:
                return dict(checks={k:True for k in CHECKS[action]},evidence_digest=evidence,
                    mode=mode,selector_sha256=selector,gate_state_digest=observed['state_digest'],
                    checkpoint=checkpoint,reporting=session,review=review['review_sha256'])
            return dict(status='offline_amendment_preflight_verified',
                evidence_digest=evidence,source_release=name,target_release=release_name(target[0]),
                selector_sha256=selector,gate_state_digest=observed['state_digest'],
                checkpoint_manifest_sha256=checkpoint['checkpoint_manifest_sha256'],
                reporting_digest=reporting,reporting_start_utc=session['reporting_start_utc'],
                operation_authorized=False,deployment_authorized=False,execution_effect='none')

    def stopped_release_capture(self,expected):
        from gold_release_switch import stopped,BASELINE,release_name
        from gold_maintenance_boundary import flat_evidence
        self.scope(expected);release=self.release_report();review=self.review_report(release)
        action=expected['action']
        if action=='gold_release_deploy' and not callable(getattr(self.reporting,'initialize',None)):
            raise PermissionError('reporting initialization provider required')
        with self.held() as guard:
            before=self.journals();state,name,selector=self.selector_state()
            if not stopped(state):raise PermissionError('verified stopped runtime required')
            raw=getattr(guard,'evidence',None)
            if not flat_evidence(raw,self.clock):raise PermissionError('fresh flat account evidence required')
            broker=hex_value(raw.get('broker_evidence_digest'),64)
            checkpoint=verified_checkpoint(self.ledger,self.destination,self.source,self.commit,self.manifest,
                trust=self.release_trust,require_source_match=action=='gold_release_deploy' and name==BASELINE)
            self.journal_compatible()
            self.verify_target(self.runtime.releases/BASELINE,BASELINE,self.commit,self.manifest)
            self.verify_target(self.runtime.releases/release_name(self.commit),release_name(self.commit),self.commit,self.manifest)
            policy=self.runtime.gate.root/'entry.json';gate=None
            if os.path.lexists(policy):
                gate=self.runtime.gate.observe()
                if gate['paused'] is not True:raise PermissionError('entry gate must remain paused')
            elif name!=BASELINE:raise PermissionError('candidate entry gate missing')
            if (before!=self.journals() or guard.local_check() is not True
                    or self.selector_state()!=(state,name,selector) or not flat_evidence(raw,self.clock)):
                raise PermissionError('release preflight state changed')
            mode=('select_and_start' if name==BASELINE else 'start_selected') if action=='gold_release_deploy' else ('select_baseline' if name==release_name(self.commit) else 'already_baseline')
            evidence=digest(dict(source=before,broker=broker,selector=selector,unit=state,gate=gate,
                review=review['review_sha256'],checkpoint=checkpoint['checkpoint_manifest_sha256'],mode=mode))
            return dict(checks={k:True for k in CHECKS[action]},evidence_digest=evidence,mode=mode,
                        selector_sha256=selector,checkpoint=checkpoint,review=review['review_sha256'])

    def release_capture(self,expected):
        from gold_release_switch import release_name
        state,name,selector=self.selector_state()
        if (expected['action']=='gold_release_deploy' and name==release_name(self.commit)
                and state.get('ActiveState')=='active' and state.get('SubState')=='running'):
            # Independently recover missing postconditions without repeating
            # a release selection or starting an already active runtime.
            release=self.release_report();review=self.review_report(release)
            if getattr(self,'amendment_policy',None) is None and not callable(getattr(self.reporting,'initialize',None)):
                raise PermissionError('reporting provider required')
            current=self.live_capture(binding('gold_postdeploy_verify',self.commit,self.manifest))
            account=current['account']
            if (not all(current['checks'].values()) or account['outstanding_episodes']!=0
                    or account['position_state']!='flat' or current['runtime']['gate']['paused'] is not True):
                raise PermissionError('reconciled paused candidate required')
            checkpoint=verified_checkpoint(self.ledger,self.destination,self.source,self.commit,self.manifest,
                trust=self.release_trust,require_source_match=False,**self.v23_checkpoint_scope())
            self.journal_compatible()
            self.verify_target(self.runtime.releases/name,name,self.commit,self.manifest)
            epoch=self.amendment_reporting() if getattr(self,'amendment_policy',None) is not None else None
            evidence=digest(dict(runtime=current['runtime'],account=current['evidence_digest'],reporting_epoch=epoch,
                selector=selector,review=review['review_sha256'],checkpoint=checkpoint['checkpoint_manifest_sha256'],mode='finish_paused'))
            return dict(checks={k:True for k in CHECKS[expected['action']]},evidence_digest=evidence,
                mode='finish_paused',selector_sha256=selector,checkpoint=checkpoint,review=review['review_sha256'])
        if getattr(self,'amendment_policy',None) is not None:
            return self.amendment_stopped_preflight(expected,capture=True)
        return self.stopped_release_capture(expected)

    def selected_runtime(self):
        """Observe the exact provisioned prior runtime for pause only.

        Target readiness and resume always require the candidate runtime.
        No request can choose an arbitrary source, account or gate identity.
        """
        policy=getattr(self,'amendment_policy',None)
        if policy is None:return self.runtime
        from gold_release_switch import release_name
        from gold_runtime_gate import EntryGate
        _,name,_=self.selector_state()
        if name==release_name(self.commit):return self.runtime
        r=self.runtime
        gate=EntryGate(*amendment_prior(policy),
            root=r.gate.root,owner=r.gate.owner,trust_root=r.gate.trust_root)
        return RuntimeObservation(gate,account=r.account,owner=r.owner,source=r.source,
            releases=r.releases,locks=r.locks,proc=r.proc,call=r.call,clock=r.clock)

    def amendment_reporting(self):
        from gold_reporting_session import reporting_origin
        p=self.amendment_policy;session=self.reporting.inspect()
        origin=reporting_origin(p)
        wanted=dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=self.commit,
            manifest_sha256=self.manifest,account_identity_sha256=hashlib.sha256(self.account.encode()).hexdigest(),
            epoch_origin_commit=origin[0],epoch_origin_manifest=origin[1],
            epoch_preserved=True,trading_authorized=False,execution_effect='none')
        if (type(session) is not dict or any(type(session.get(k)) is not type(v) or session[k]!=v for k,v in wanted.items())
                or type(session.get('reporting_start_utc')) is not int or not 0<session['reporting_start_utc']<=int(self.clock())):
            raise PermissionError('original reporting epoch unverified')
        hex_value(session.get('reporting_digest'),64)
        return session

    def apply_amendment_release(self,expected,*,state_digest,request_id,fingerprint):
        """Existing one-shot operation boundary; code-only, epoch-preserving.

        Interrupted selector/gate pairs fail closed. No automatic compensation,
        database restoration or replay of an uncertain start is attempted.
        """
        import fcntl
        from gold_release_switch import switch_paused_pair,start_paused,release_name,stopped
        from gold_runtime_gate import EntryGate
        for value in (state_digest,request_id,fingerprint):hex_value(value,64)
        self.check_operation(expected)
        planned=self.capture
        if planned is None or planned['state_digest']!=state_digest:
            raise PermissionError('fresh held amendment observation required')
        current=self.release_capture(expected)
        if digest(dict(expected,**{k:current[k] for k in ('checks','evidence_digest')}))!=state_digest:
            raise PermissionError('amendment state changed')
        session=self.amendment_reporting();epoch=hex_value(session.get('reporting_digest'),64)
        p=self.amendment_policy;prior=amendment_prior(p)
        candidate=(self.commit,self.manifest)
        deploy=expected['action']=='gold_release_deploy'
        if not deploy and expected['action']!='gold_release_rollback':raise PermissionError('release action required')
        source,target=(prior,candidate) if deploy else (candidate,prior)
        gate=self.runtime.gate
        target_gate=EntryGate(*target,root=gate.root,owner=gate.owner,trust_root=gate.trust_root)
        if planned['mode']=='switch_pair':
            source_gate=EntryGate(*source,root=gate.root,owner=gate.owner,trust_root=gate.trust_root)
            switch_paused_pair(source_gate=source_gate,target_gate=target_gate,
                expected_state_digest=planned['gate_state_digest'],expected_selector_sha256=planned['selector_sha256'],
                maintenance=self.held,verify_release=self.verify_target,
                prior_commit=prior[0],prior_manifest=prior[1],candidate_commit=self.commit,candidate_manifest=self.manifest,
                direction='deploy' if deploy else 'rollback',root=self.runtime.releases,unit_dir=self.unit_dir,
                call=self.runtime.call,trust=self.release_trust,directory=self.release_directory)
        elif planned['mode'] not in ('target_selected','finish_paused'):
            raise PermissionError('unsupported amendment transition')
        if deploy:
            if planned['mode']!='finish_paused':
                start_paused(gate=target_gate,verify_release=self.verify_target,maintenance=self.held,
                    verify_runtime=self.verify_started,root=self.runtime.releases,call=self.runtime.call)
            with gate._locked(fcntl.LOCK_EX):
                proof=self.live_capture(binding('gold_postdeploy_verify',self.commit,self.manifest),
                    inspector=self.runtime.inspect_locked)
                if (not all(proof['checks'].values()) or proof['account']['position_state']!='flat'
                        or proof['account']['outstanding_episodes']!=0 or proof['runtime']['gate']['paused'] is not True):
                    raise RuntimeError('amendment startup reconciliation unverified')
        else:
            state,name,_=self.selector_state()
            if (not stopped(state) or name!=release_name(target[0]) or target_gate.observe()['paused'] is not True
                    or self.verify_target(self.runtime.releases/name,name,*target) is not True):
                raise RuntimeError('code-only amendment rollback unverified')
        if self.reporting.inspect()!=session or self.reporting.inspect()['reporting_digest']!=epoch:
            raise RuntimeError('original reporting epoch changed')
        self.check_operation(expected)
        return dict(execution_effect=EFFECTS[expected['action']],postcondition_verified=True)

    def live_capture(self,expected,*,inspector=None):
        from gold_maintenance_boundary import flat_evidence,current_flat_evidence
        from gold_release_registry import current_exposure_policy
        from gold_release_switch import release_name
        self.scope(expected)
        release=self.release_report()
        self.verify_target(self.runtime.releases/release_name(self.commit),release_name(self.commit),self.commit,self.manifest)
        selected=self.selected_runtime() if getattr(self,'amendment_policy',None) is not None else self.runtime
        if selected is not self.runtime and expected['action'] not in ('gold_entry_pause','gold_reconcile'):
            raise PermissionError('candidate runtime required')
        inspect=selected.inspect if inspector is None else inspector
        current_only=(current_exposure_policy(getattr(self,'amendment_policy',None))
            and expected['action'] in ('gold_entry_pause','gold_resume','gold_postdeploy_verify'))
        first=inspect()
        if current_only:
            if not callable(getattr(self,'current_probe',None)):
                raise PermissionError('current broker evidence provider unavailable')
            raw=self.current_probe()
        else:
            raw=self.probe()
        wanted=dict(symbol='XAUTUSD',environment='demo',journal_read_only=True,broker_requests='GET only',
            operation_authorized=False,execution_effect='none',demo_identity_verified=True,
            account_identity_sha256=hashlib.sha256(self.account.encode()).hexdigest(),
            broker_snapshot_unchanged=True,active_orders_complete=True)
        if (type(raw) is not dict or any(type(raw.get(k)) is not type(v) or raw[k]!=v for k,v in wanted.items())
                or type(raw.get('observed_at')) is not int or not 0<=int(self.clock())-raw['observed_at']<=30
                or any(type(raw.get(k)) is not int or raw[k]!=0 for k in ('unresolved_order_count','pending_management_count'))):
            raise PermissionError('fresh account-scoped evidence required')
        owned=(type(raw.get('outstanding_episodes')) is int and raw['outstanding_episodes']==1
            and type(raw.get('outstanding_episodes_after_read')) is int and raw['outstanding_episodes_after_read']==1
            and raw.get('recovery_replay_status')=='owned_open' and raw.get('position_state') in ('long','short')
            and raw.get('bracket_state')=='matching_legs_observed')
        flat=current_flat_evidence(raw,self.clock) if current_only else flat_evidence(raw,self.clock)
        # Open exposure still needs the full existing protective-management proof.
        owned=owned and raw.get('complete_fill_history') is True
        if not (flat or owned):raise PermissionError('position management evidence unverified')
        broker=hex_value(raw.get('broker_evidence_digest'),64)
        after=inspect()
        if any(first.get(k)!=after.get(k) for k in ('process_id','process_start_ticks','gate')):
            raise PermissionError('runtime or gate changed during broker observation')
        if first.get('runtime_identity_verified') is not True or after.get('runtime_identity_verified') is not True:
            raise PermissionError('runtime identity unverified')
        base=hex_value(release.get('base_manifest_sha256'),64);review_digest=None;reporting_digest=None
        if expected['action']=='gold_resume':
            resume_statuses=('entry_scanning_paused','entry_boundary_already_observed','no_candidate')
            if (getattr(self,'amendment_policy',None) or {}).get('version')==4:
                resume_statuses+=('protected_entry_paused',)
            if (raw['outstanding_episodes']!=0 or not flat
                    or after['gate']['paused'] is not True or after.get('controller_status') not in resume_statuses
                    or (not current_only and raw.get('journal_reconciliation_verified') is not True)
                    or self.review is None or self.reporting is None):
                raise PermissionError('verified flat paused runtime and reviewed reporting session required')
            review=self.review_report(release)
            review_digest=hex_value(review.get('review_sha256'),64)
            session=self.reporting.inspect()
            wanted_session=dict(initialized=True,symbol='XAUTUSD',environment='demo',commit_sha=self.commit,
                manifest_sha256=self.manifest,account_identity_sha256=wanted['account_identity_sha256'],
                trading_authorized=False,execution_effect='none')
            if type(session) is not dict or any(type(session.get(k)) is not type(v) or session[k]!=v for k,v in wanted_session.items()):
                raise PermissionError('protected reporting session unverified')
            reporting_digest=hex_value(session.get('reporting_digest'),64)
            if self.runtime.operating_window() is not True:raise PermissionError('existing entry calendar does not allow resume')
        identity={k:after[k] for k in ('process_id','process_start_ticks','gate')}
        evidence=digest(dict(runtime=identity,broker=broker,base_manifest=base,review=review_digest,
                             reporting=reporting_digest,commit=self.commit,manifest=self.manifest))
        checks={k:True for k in checks_for(expected)}
        if expected['action'] in ('gold_reconcile','gold_postdeploy_verify') and raw.get('journal_reconciliation_verified') is not True:
            for key in ('journal_consistency','reconciled'):
                if key in checks:checks[key]=False
        if expected['action']=='gold_reconcile':
            # Diagnostic endpoint remains truthful even when historical attribution is incomplete.
            checks['complete_exchange_history']=raw.get('complete_fill_history') is True
            checks['historical_attribution']=raw.get('recovery_replay_status') in ('owned_open','closed','terminal_no_fill','no_outstanding_episodes') and raw.get('complete_fill_history') is True
        return dict(checks=checks,evidence_digest=evidence,runtime=identity,account=raw)

    def observe(self,expected):
        if expected.get('action')=='gold_checkpoint':return super().observe(expected)
        if expected.get('action') in ('gold_release_deploy','gold_release_rollback'):
            capture=self.release_capture(expected)
        elif expected.get('action') in ('gold_entry_pause','gold_resume','gold_reconcile','gold_postdeploy_verify'):
            capture=self.live_capture(expected)
        else:raise PermissionError('effect integration incomplete')
        raw={k:capture[k] for k in ('checks','evidence_digest')}
        if self.operation==expected:
            self.capture=dict(capture,state_digest=digest(dict(expected,**raw)))
        return raw

    @contextmanager
    def exclusive(self,expected):
        import fcntl
        self.scope(expected)
        if self.operation is not None or expected['action'] not in MUTATIONS:
            raise PermissionError('unsupported or nested operation')
        gate=self.runtime.gate;gate.trust_root(gate.root)
        # Provisioned alongside the existing stable entry lock. No caller can
        # select a lock path or replace its inode through this interface.
        fd=gate._open('operation.lock')
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            info=os.fstat(fd);self.operation_inode=(info.st_dev,info.st_ino)
            self.operation=dict(expected)
            if expected['action']=='gold_checkpoint':
                with super().exclusive(expected):yield
            else:yield
        finally:
            self.operation=None;self.capture=None;self.operation_inode=None;os.close(fd)

    def check_operation(self,expected):
        current=(self.runtime.gate.root/'operation.lock').lstat()
        if (self.operation!=expected or self.operation_inode!=(current.st_dev,current.st_ino)
                or current.st_nlink!=1):
            raise PermissionError('stable held operation boundary required')

    def apply(self,expected,*,state_digest,request_id,fingerprint):
        self.scope(expected)
        self.check_operation(expected)
        if expected['action']=='gold_checkpoint':
            result=super().apply(expected,state_digest=state_digest,request_id=request_id,fingerprint=fingerprint)
            self.check_operation(expected)
            return result
        if expected['action'] in ('gold_release_deploy','gold_release_rollback'):
            return self.apply_release(expected,state_digest=state_digest,request_id=request_id,fingerprint=fingerprint)
        hex_value(request_id,64);hex_value(fingerprint,64);hex_value(state_digest,64)
        if (expected['action'] not in ('gold_entry_pause','gold_resume') or self.operation!=expected
                or self.capture is None or self.capture['state_digest']!=state_digest):
            raise PermissionError('fresh held gate observation required')
        before=self.capture['runtime']
        if expected['action']=='gold_resume':
            from gold_release_switch import resume_gate
            def ready():
                capture=self.live_capture(expected,inspector=self.runtime.inspect_locked)
                raw={k:capture[k] for k in ('checks','evidence_digest')}
                self.check_operation(expected)
                return digest(dict(expected,**raw))==state_digest
            result=resume_gate(self.runtime.gate,before['gate']['state_digest'],verify_ready=ready)
            try:
                after=self.runtime.inspect();self.check_operation(expected)
                if (result.get('paused') is not False or after['gate']['paused'] is not False
                        or any(after[k]!=before[k] for k in ('process_id','process_start_ticks'))):
                    raise RuntimeError('entry resume outcome unconfirmed; do not replay')
            except Exception:
                # Compensate only by denying NEW entries. Never retry resume,
                # touch protective orders or claim that compensation succeeded.
                try:
                    current=self.runtime.gate.observe()
                    self.runtime.gate.pause(current['state_digest'])
                except Exception:pass
                raise
            return dict(execution_effect=EFFECTS['gold_resume'],postcondition_verified=True)
        selected=self.selected_runtime() if getattr(self,'amendment_policy',None) is not None else self.runtime
        result=selected.gate.pause(before['gate']['state_digest'])
        after=self.live_capture(expected)['runtime']
        self.check_operation(expected)
        if (result.get('paused') is not True or after['gate']['paused'] is not True
                or any(after[k]!=before[k] for k in ('process_id','process_start_ticks'))):
            raise RuntimeError('entry pause outcome unconfirmed; do not replay')
        return dict(execution_effect=EFFECTS['gold_entry_pause'],postcondition_verified=True)

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()

def verify_host_claim(request_id,fingerprint,action,arguments,*,ledger=HOST_LEDGER,clock=time.time):
    # The root host ledger records the exact approved arguments AFTER its
    # independent authorization check. Legacy rows lack that binding and
    # must not be treated as authority for Gold operations.
    from admin_operation_spec import digest as approved_digest,validate
    hex_value(request_id,64);hex_value(fingerprint,64)
    if action not in MUTATIONS:return False
    validate(action,arguments)
    wanted=approved_digest(dict(operation=action,arguments=arguments))
    path=trusted(Path(ledger))
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        fields={r[1] for r in db.execute("PRAGMA table_info(claims)")}
        if not {"request_id","fingerprint","operator","operation","claimed_at","result","completed_at","arguments_digest"}<=fields:
            return False
        row=db.execute("SELECT fingerprint,operation,claimed_at,result,completed_at,operator,arguments_digest FROM claims WHERE request_id=?",
                       (request_id,)).fetchone()
    return bool(row and row[0]==fingerprint and row[1]==action and type(row[2]) is int
                and 0<=int(clock())-row[2]<=120 and row[3] is None and row[4] is None
                and isinstance(row[5],str) and row[5] and row[6]==wanted)

class Backend:
    def __init__(self,adapter,ledger,*,claim=verify_host_claim,clock=time.time):
        self.adapter=adapter;self.ledger=Path(ledger);self.claim=claim;self.clock=clock

    def initialize(self):
        # Provision only a dedicated backend ledger, never a trading journal.
        with closing(sqlite3.connect(self.ledger)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS gold_control_claims(request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, action TEXT NOT NULL, binding TEXT NOT NULL, claimed_at INTEGER NOT NULL, result TEXT)")
            db.commit()

    def observation(self,expected):
        raw=self.adapter.observe(dict(expected))
        if type(raw) is not dict or set(raw)!={"checks","evidence_digest"}:
            raise ValueError("invalid adapter observation")
        checks=raw["checks"]
        if type(checks) is not dict or set(checks)!=set(checks_for(expected)) or any(type(v) is not bool for v in checks.values()):
            raise ValueError("invalid adapter checks")
        hex_value(raw["evidence_digest"],64)
        return dict(expected,observed_at=int(self.clock()),state_digest=digest(dict(expected,**raw)),
                    checks=checks,operation_authorized=False,execution_effect="none")

    def dispatch(self,request,*,peer_uid):
        if peer_uid!=0:raise PermissionError("root host controller required")
        if type(request) is not dict:raise ValueError("invalid request")
        method=request.get("method");action=request.get("action")
        if method not in ("observe","plan","execute"):raise ValueError("invalid method")
        expected=binding(action,request.get("commit_sha"),request.get("manifest_sha256"))
        fields=set(expected)|{"method"}
        if method!="observe":fields.add("state_digest")
        if method=="execute":fields|={"request_id","fingerprint"}
        if set(request)!=fields or any(request[k]!=v for k,v in expected.items()):
            raise ValueError("invalid request scope")
        if method=="observe":return self.observation(expected)
        if action not in MUTATIONS:raise ValueError("read-only action")
        state=hex_value(request["state_digest"],64)
        if method=="plan":
            obs=self.observation(expected)
            if state!=obs["state_digest"] or not all(obs["checks"].values()):raise PermissionError("state or prerequisites changed")
            return obs
        rid=hex_value(request["request_id"],64);fp=hex_value(request["fingerprint"],64)
        arguments={k:request[k] for k in ("commit_sha","manifest_sha256","state_digest")}
        if not self.claim(rid,fp,action,arguments):raise PermissionError("host claim unavailable")
        # Adapter must hold a shared protocol's exclusive execution boundary;
        # in production this must cover the actual Gold writer and broker state.
        with self.adapter.exclusive(expected):
            obs=self.observation(expected)
            if state!=obs["state_digest"] or not all(obs["checks"].values()) or not self.claim(rid,fp,action,arguments):
                raise PermissionError("final state or claim changed")
            with closing(sqlite3.connect(self.ledger,timeout=2)) as db:
                db.execute("PRAGMA synchronous=FULL")
                with db:
                    db.execute("INSERT INTO gold_control_claims VALUES(?,?,?,?,?,NULL)",
                               (rid,fp,action,digest(request),int(self.clock())))
                # Never retry an effect after an uncertain outcome.
                # The adapter is responsible for actual independently checked postconditions.
                post=self.adapter.apply(dict(expected),state_digest=state,request_id=rid,fingerprint=fp)
                fields={'execution_effect','postcondition_verified'}
                if action=='gold_checkpoint':fields.add('checkpoint_manifest_sha256')
                if (type(post) is not dict or set(post)!=fields or post['execution_effect']!=EFFECTS[action]
                        or post['postcondition_verified'] is not True):
                    raise RuntimeError("effect outcome unknown; do not replay")
                if action=='gold_checkpoint':hex_value(post['checkpoint_manifest_sha256'],64)
                result=dict(expected,state_digest=state,request_id=rid,fingerprint=fp,status="succeeded",**post)
                with db:db.execute("UPDATE gold_control_claims SET result=? WHERE request_id=?",(canonical(result).decode(),rid))
                return result

def serve_one(sock,backend):
    """Bounded local transport. Caller owns protected socket provisioning."""
    try:
        peer=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))[1]
        if peer!=0:raise PermissionError("wrong peer")
        sock.settimeout(5)
        with sock.makefile("rb") as f:raw=f.readline(8193)
        if len(raw)>8192 or not raw.endswith(b"\n"):raise ValueError("invalid frame")
        request=json.loads(raw,object_pairs_hook=unique)
        response=backend.dispatch(request,peer_uid=peer)
    except Exception:
        response={"error":"denied_or_outcome_unconfirmed"}
    sock.sendall(canonical(response)+b"\n")
