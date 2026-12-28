"""Standalone demo cutover. Only the signed, opt-in Gold socket provider uses this adapter.

No order API, configuration arguments, credential writes, or direct registration.
The existing Backend and root host ledger retain their independent one-shot claims.
"""
import fcntl
import os
from pathlib import Path
import pwd
import sqlite3
import stat
import subprocess
import tempfile
import time
from contextlib import closing, contextmanager

import ema_runtime as rt
import vm_release as vm
from consolidated_staging import _private_write, _sync_dir
from ema_package import tree_digest
from gold_control_backend import Backend, digest, flock_writers, verify_host_claim
from gold_control_client import EFFECTS, binding, checks_for
from gold_release_registry import Registry, bounded, protected_directory, sha, decode
from gold_runtime_gate import EntryGate, ROOT, canonical
from gold_v42_registry import PROFILE, PREVIOUS, require
from host_operations import STATE

DATA = Path('/var/lib/recover-gold-clean')
DB = DATA / 'orders.sqlite'
LOCK = DATA / 'orders.sqlite.lock'
HB = DATA / 'ema_status.json'
ENV = Path('/etc/recover-gold/clean-execution.env')
ORIGINAL = 'f2626d08ac2c795b3ab1c65210e57b5abdb3df9d0ec0818d35485ff018e1b546'
UNIT = Path('/etc/systemd/system') / rt.UNIT
DROP = Path(str(UNIT) + '.d/execution.conf')
FILES = {UNIT: '766b096cd7020d6b1a3bc52a75214e619968d745ef1ac4d5dbb6111efa3c165a',
         DROP: 'f5ae2982eea376913804c452eb7755cec2004433dba83e2aaab28185d6142860'}
LEGACY_ENV = '605bf6dcf8013c33431addbd4f757fe2d6a6df8307585be77f8594f6f77e66c2'
CHECKPOINT = ROOT / ('standalone-' + PROFILE.commit)
FLAGS = ('GOLD_RELEASE_COMMIT', 'GOLD_RELEASE_MANIFEST', 'GOLD_EXECUTION_ENABLED')
DEPLOY = 'gold_release_deploy'
ROLLBACK = 'gold_release_rollback'
RESUME = 'gold_resume'
SAVE = 'gold_checkpoint'
PAUSE = 'gold_entry_pause'
VERIFY = 'gold_postdeploy_verify'


def flags(pair, enabled):
    return dict(zip(FLAGS, (*pair, '1' if enabled else '0')))


def render(pair, enabled):
    return ''.join(f'{k}={v}\n' for k, v in flags(pair, enabled).items()).encode()


def ctl(*args):
    return subprocess.check_output(['/usr/bin/systemctl', *args], text=True, timeout=100,
                                   env={'PATH': '/usr/bin:/bin', 'LANG': 'C'}).strip()


def verify_unit():
    for p, pin in FILES.items():
        require(sha(bounded(p, 8192)) == pin, 'unit differs')
    config = ctl('show', rt.UNIT, '-p',
                 'User,Group,KillMode,WorkingDirectory,FragmentPath,DropInPaths,NeedDaemonReload')
    require(dict(line.split('=', 1) for line in config.splitlines()) == dict(
        User='recovertrading', Group='recovertrading', KillMode='control-group',
        WorkingDirectory=str(rt.CURRENT), FragmentPath=str(UNIT), DropInPaths=str(DROP),
        NeedDaemonReload='no'), 'unexpected effective unit')
    require(ctl('show', 'recover-gold-v2-mark-demo.service', '-p', 'ActiveState', '--value')
            == 'inactive', 'legacy execution service active')


def verify_inventory(profile):
    path = protected_directory(rt.release_path(profile))
    files = {}
    for file in path.rglob('*'):
        st = file.lstat()
        require(st.st_uid == 0 and st.st_gid == 0 and not st.st_mode & 0o002
                and not stat.S_ISLNK(st.st_mode), 'untrusted release')
        if stat.S_ISDIR(st.st_mode):
            continue
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, 'unexpected runtime file')
        if '__pycache__' in file.parts and file.suffix == '.pyc':
            continue
        require(len(files) < profile.file_limit, 'too many files')
        files[file.relative_to(path).as_posix()] = sha(rt.trusted(file, 0, 2**20, profile))
    require(len(files) == profile.file_limit and tree_digest(files) == profile.tree,
            'wrong runtime inventory')


def owned(path):
    st = path.lstat()
    uid = pwd.getpwnam('recovertrading').pw_uid
    require(path.resolve(strict=True) == path and stat.S_ISREG(st.st_mode) and st.st_uid == uid
            and st.st_nlink == 1 and not st.st_mode & 0o022, 'unexpected runtime state file')
    return st


def journal(db):
    require(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'damaged journal')
    rows = db.execute('SELECT client_id,ny_date,payload,state,acknowledgement,order_id '
                      'FROM demo_orders ORDER BY client_id').fetchall()
    for cid, day, payload, state, ack, oid in rows:
        require(state in ('closed', 'cancelled', 'canceled') and ack and type(oid) is int,
                'unresolved demo submission')
        p, a = decode(payload), decode(ack)
        require(p['client_order_id'] == cid == a['client_id'] and p['product_id'] == 181689
                and p['reduce_only'] is False and a['state'] == state and a['order_id'] == oid
                and type(a['filled']) is int and type(a['remaining']) is int
                and min(a['filled'], a['remaining']) >= 0
                and a['filled'] + a['remaining'] == p['size']
                and (state != 'closed' or a['remaining'] == 0), 'journal identity mismatch')
    exits = []
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='v42_emergency_exits'").fetchone():
        exits = db.execute('SELECT * FROM v42_emergency_exits ORDER BY owner_id').fetchall()
        require(not db.execute("SELECT 1 FROM v42_emergency_exits WHERE state IS NOT 'resolved'").fetchone(),
                'emergency close unresolved')
    return digest([rows, exits])


def journal_hash():
    original = owned(DB)
    require(original.st_size <= 64 * 1024**2, 'oversize ledger')
    with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        result = journal(db)
    require(os.path.samestat(original, owned(DB)), 'ledger replaced')
    return result


# Only the service user runs the signed GET-only reader. Never load engine modules as root.
PROBE = """import sys,os,json
sys.path.insert(0,sys.argv[1])
from recover_trading.broker import DeltaDemo,DEMO_API
from clean_gold.demo_reader import DemoReader
from clean_gold.runtime_config import RuntimeConfig
from clean_gold.v42_exit import EmergencyExit
from clean_gold.v42 import V42Scanner
from clean_gold.strategy import eligible
from datetime import datetime,timezone
c=RuntimeConfig(os.environ['RECOVER_GOLD_V2_ACCOUNT'],181689)
if DEMO_API!='https://cdn-ind.testnet.deltaex.org' or c.leverage!=20 or not callable(EmergencyExit.submit):
    raise ValueError('invalid demo profile')
b=DeltaDemo(os.environ['RECOVER_GOLD_DEMO_KEY'],os.environ['RECOVER_GOLD_DEMO_SECRET'])
reader=DemoReader(b,account_id=c.account_id,product_id=c.product_id)
s=reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)
orders=reader.complete_order_observation()
if s.signed_size or not s.flat or orders:
    raise ValueError('exposure or pending orders')
print(json.dumps(dict(flat=True,window=eligible(datetime.now(timezone.utc),None,True))))
"""


def account():
    user = pwd.getpwnam('recovertrading')
    env = {key: os.environ[key] for key in ('RECOVER_GOLD_V2_ACCOUNT', 'RECOVER_GOLD_DEMO_KEY',
                                           'RECOVER_GOLD_DEMO_SECRET')}
    require(all(env.values()) and env['RECOVER_GOLD_V2_ACCOUNT'].isdigit(), 'demo account required')
    start = time.monotonic()
    run = subprocess.run(['/usr/bin/python3', '-IB', '-X', 'pycache_prefix=/nonexistent', '-c',
                          PROBE, str(rt.release_path(PROFILE))], env=env, user=user.pw_uid,
                         group=user.pw_gid, extra_groups=[], stdin=subprocess.DEVNULL, capture_output=True,
                         timeout=18)
    require(run.returncode == 0 and len(run.stdout) < 512 and time.monotonic()-start < 18,
            'flat demo evidence unavailable')
    result = decode(run.stdout)
    require(result['flat'] is True and type(result['window']) is bool, 'invalid broker observation')
    return digest(env['RECOVER_GOLD_V2_ACCOUNT']), result['window']

def pair(profile):
    return profile.commit, profile.manifest


def gate_for(scope):
    return EntryGate(*scope, root=rt.ENTRY.parent)


def get_gate():
    doc = decode(bounded(rt.ENTRY, 4096))
    scope = doc['commit_sha'], doc['manifest_sha256']
    require(scope in (rt.PREVIOUS_ENTRY, pair(PROFILE), pair(PREVIOUS)), 'unknown gate')
    obs = gate_for(scope)._read()
    require(obs == doc, 'gate changed')
    if scope == rt.PREVIOUS_ENTRY:
        require(digest(obs) == ORIGINAL, 'unexpected legacy entry record')
    return obs


def runtime(profile, gate, enabled):
    st = rt.service()
    require(st['ActiveState'] == 'active' and st['SubState'] == 'running' and st['MainPID'].isdigit()
            and int(st['MainPID']) > 0 and st['WorkingDirectory'] == str(rt.CURRENT), 'service inactive')
    pid = st['MainPID']
    proc = Path('/proc') / pid
    uid = pwd.getpwnam('recovertrading').pw_uid
    require(proc.stat().st_uid == uid and rt.active_profile() == profile and rt.inventory_matches(profile)
            and (proc/'cmdline').read_bytes() == b'/usr/bin/python3\0-m\0clean_gold\0'
            and (proc/'cwd').resolve(strict=True) == rt.release_path(profile)
            and flock_writers(owned(LOCK)) == [pid], 'runtime ownership')
    scope = gate['commit_sha'], gate['manifest_sha256']
    require(scope == pair(profile) or (profile == PREVIOUS and scope == rt.PREVIOUS_ENTRY
            and digest(gate) == ORIGINAL), 'runtime gate mismatch')
    values = {}
    for item in (proc/'environ').read_bytes().split(b'\0'):
        k, _, v = item.partition(b'=')
        if k in [n.encode() for n in (*FLAGS, 'GOLD_DEMO_ACCOUNT_ID', 'GOLD_DEMO_PRODUCT_ID',
                                      'GOLD_LEDGER_PATH', 'GOLD_HEARTBEAT_PATH')]:
            require(k.decode() not in values, 'duplicate environment key')
            values[k.decode()] = v.decode()
    require(values == dict(flags(scope, enabled), GOLD_DEMO_ACCOUNT_ID=os.environ['RECOVER_GOLD_V2_ACCOUNT'],
            GOLD_DEMO_PRODUCT_ID='181689', GOLD_LEDGER_PATH=str(DB), GOLD_HEARTBEAT_PATH=str(HB)),
            'wrong active release configuration')
    env = bounded(ENV, 1024)
    if scope == rt.PREVIOUS_ENTRY:
        require(sha(env) == LEGACY_ENV and enabled, 'legacy binding changed')
    else:
        require(env == render(scope, enabled), 'execution file differs')
    heartbeat = decode(rt.trusted(HB, uid, 65536))
    require(heartbeat['pid'] == int(pid) and heartbeat['symbol'] == 'XAUTUSD'
            and heartbeat['mode'] == 'demo_ema_multiframe' and not heartbeat['errors']
            and heartbeat['controller']['status'] in ('no_entry','decision_ready','entries_paused')
            and heartbeat['execution_effect'] == 'none' and rt.fresh(heartbeat['timestamp'], time.time()),
            'healthy idle heartbeat required')
    require(rt.service() == st, 'service changed')
    return {'pid': pid, 'started': st['ActiveEnterTimestamp'], 'restarts': st['NRestarts'],
            'release': profile.commit, 'gate': digest(gate), 'config': sha(env)}


def reporting(profile, pid):
    r = rt.report('gold_broker_evidence')
    require(r['status'] == 'observed' and r['runtime_fresh'] and r['broker_available']
            and r['pid'] == int(pid) and r['release']['commit'] == profile.commit
            and r['broker']['orders_complete'] and r['broker']['signed_contracts'] == 0
            and r['broker']['open_order_count'] == 0 and not r['errors'], 'reports unavailable or exposed')
    if profile == PROFILE:
        require(r['reported_blocker'] is None and r['detail']
                and r['entry_record']['matches_review_binding'], 'V4.2 reporting identity')
    return bool(r['detail'] and r['detail']['session_open'])


def replace_bytes(path, old, data):
    protected_directory(path.parent)
    require(bounded(path, 4096) == old, 'file changed before update')
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.standalone-')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), 0o644)
            os.fsync(f.fileno())
        require(bounded(path, 4096) == old, 'concurrent change')
        os.replace(name, path)
        _sync_dir(path.parent)
        require(bounded(path, 4096) == data, 'update unconfirmed')
    finally:
        Path(name).unlink(missing_ok=True)


def transition(old, new_profile, paused):
    require(type(paused) is bool and old['generation'] < 2**63-2, 'invalid generation')
    require(old['paused'] or (paused and new_profile == PROFILE
            and (old['commit_sha'],old['manifest_sha256']) == pair(PROFILE)), 'cannot move live gate')
    require(paused or (new_profile == PROFILE and
            (old['commit_sha'],old['manifest_sha256']) == pair(PROFILE)), 'cannot resume another release')
    return dict(old, commit_sha=new_profile.commit, manifest_sha256=new_profile.manifest,
                generation=old['generation']+1, paused=paused)


def move_gate(old, profile, paused=True):
    require(get_gate() == old, 'entry state changed')
    new = transition(old, profile, paused)
    raw = bounded(rt.ENTRY, 4096)
    require(decode(raw) == old, 'entry state changed')
    replace_bytes(rt.ENTRY, raw, canonical(new))
    require(get_gate() == new, 'gate postcondition')
    return new


def switch_path(old, new):
    pointer = rt.CURRENT
    parent = protected_directory(pointer.parent)
    require(pointer.is_symlink() and pointer.lstat().st_uid == 0 and rt.active_profile() == old,
            'unexpected selector')
    with tempfile.TemporaryDirectory(dir=parent, prefix='.select-') as d:
        link = Path(d)/'candidate'
        link.symlink_to(rt.release_path(new))
        require(rt.active_profile() == old, 'selector moved')
        os.replace(link, pointer)
        _sync_dir(parent)
    require(rt.active_profile() == new and rt.inventory_matches(new), 'selector postcondition')


def registered():
    rev = vm.active()
    vm.verify_selected_backend(rev)
    build = decode(bounded(Path(__file__).with_name('BUILD-REVISION.json'), 4096))
    require(build == {'commit':rev, 'source':'committed_git_objects'}, 'controller version changed')
    registry = Registry(STATE)
    proof = registry.inspect(*pair(PROFILE))
    require(proof['status'] == 'registered_review' and proof['registered'] is True
            and proof['integrity_verified'] is True and proof['signature_verified'] is True
            and proof['independent_review_verified'] is True, 'unverified registration')
    verify_unit()
    verify_inventory(PREVIOUS)
    verify_inventory(PROFILE)
    return digest([rev, proof])


def save_checkpoint(doc):
    protected_directory(ROOT)
    require(not os.path.lexists(CHECKPOINT), 'already checkpointed')
    with tempfile.TemporaryDirectory(dir=ROOT, prefix='.checkpoint-') as temp:
        folder = Path(temp)/'data'
        folder.mkdir(mode=0o700)
        with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            with closing(sqlite3.connect(folder/'orders.sqlite')) as out:
                db.backup(out)
                require(journal(out) == doc['journal'], 'checkpoint data changed')
        os.chmod(folder/'orders.sqlite', 0o600)
        data = canonical(dict(state=doc, backup=sha(bounded(folder/'orders.sqlite',64*1024**2))))
        _private_write(folder/'manifest.json', data)
        _sync_dir(folder)
        require(not os.path.lexists(CHECKPOINT), 'checkpoint collision')
        folder.rename(CHECKPOINT)
        _sync_dir(ROOT)
    return sha(data)


def checkpoint():
    protected_directory(CHECKPOINT)
    raw = bounded(CHECKPOINT/'manifest.json', 8192)
    doc = decode(raw)
    require(sha(bounded(CHECKPOINT/'orders.sqlite',64*1024**2)) == doc['backup'], 'backup changed')
    with closing(sqlite3.connect((CHECKPOINT/'orders.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        require(journal(db) == doc['state']['journal'], 'checkpoint ledger invalid')
    return doc['state'], sha(raw)

def preconditions(action, profile, gate, enabled):
    require(action in (SAVE, DEPLOY, RESUME, PAUSE, ROLLBACK, VERIFY), 'unsupported standalone action')
    require(profile == (PREVIOUS if action in (SAVE, DEPLOY) else PROFILE), 'wrong service revision')
    if action in (SAVE, DEPLOY):
        require(enabled and digest(gate) == ORIGINAL, 'initial pause changed')
    if action in (SAVE, DEPLOY, RESUME, ROLLBACK):
        require(gate['paused'] is True, 'entries must be paused')
    if action == PAUSE:
        require(enabled and gate['paused'] is False, 'expected enabled runtime')
    if profile == PROFILE:
        require((gate['commit_sha'],gate['manifest_sha256']) == pair(PROFILE), 'wrong V4.2 policy')


def observe_state(action):
    revision = registered()
    profile = rt.active_profile()
    gate = get_gate()
    enabled = (profile == PREVIOUS or bounded(ENV,1024) == render(pair(PROFILE),True))
    preconditions(action, profile, gate, enabled)
    identity = runtime(profile, gate, enabled)
    journal_id = journal_hash()
    session = reporting(profile, identity['pid'])
    account_id, window = account()
    require(action != RESUME or (window and session), 'operating window closed')
    require(journal_id == journal_hash() and get_gate()==gate
            and runtime(profile, gate, enabled)==identity, 'observation changed')
    state = dict(runtime=identity, journal=journal_id, account=account_id, review=revision,
                 paused=gate['paused'], window=window, session=session)
    if action == SAVE:
        require(not os.path.lexists(CHECKPOINT), 'checkpoint already exists')
    else:
        saved, backup = checkpoint()
        require(saved['review']==revision and saved['account']==account_id, 'checkpoint scope changed')
        if action == DEPLOY:
            require(saved == state, 'source changed after checkpoint')
        if action == RESUME:
            require(saved['journal']==journal_id, 'reconcile changed journal before initial resume')
        state['checkpoint'] = backup
    return state


def stopped():
    service = rt.service()
    require(service['ActiveState']=='inactive' and service['MainPID']=='0'
            and not flock_writers(owned(LOCK)), 'prior execution owner not stopped')


def wait_running(profile, gate, enabled, old_pid, since):
    end = time.monotonic() + 45
    while time.monotonic() < end:
        try:
            result = runtime(profile, gate, enabled)
            require(result['pid'] != old_pid, 'old process remains')
            hb = decode(rt.trusted(HB,pwd.getpwnam('recovertrading').pw_uid,65536))
            require(hb['timestamp'] >= since and hb['pid']==int(result['pid']), 'stale heartbeat')
            reporting(profile, result['pid'])
            return result
        except (OSError,ValueError,RuntimeError,KeyError,subprocess.SubprocessError):
            time.sleep(1)
    raise RuntimeError('healthy heartbeat and synchronized publisher required; entries remain paused')


def flat_recheck(state, *, resume=False):
    require(registered()==state['review'] and journal_hash()==state['journal'], 'release or ledger changed')
    account_id, window = account()
    require(state['account']==account_id and (not resume or window),'account or window changed')


def change_service(action, state):
    previous = PREVIOUS if action==DEPLOY else PROFILE
    target = PREVIOUS if action==ROLLBACK else PROFILE
    resume = action==RESUME
    gate = get_gate()
    old_env = bounded(ENV,1024)
    require(gate['paused'] and digest(gate)==state['runtime']['gate']
            and sha(old_env)==state['runtime']['config'], 'paused state required')
    old_pid = state['runtime']['pid']
    require(rt.service()['MainPID']==old_pid and flock_writers(owned(LOCK))==[old_pid], 'owner changed')
    if not resume or old_env != render(pair(PROFILE),True):
        ctl('stop',rt.UNIT)
        stopped()
        # After shutdown, never replace the engine lock or restore a stale trading database.
        with LOCK.open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            require(os.path.samestat(owned(LOCK),os.fstat(lock.fileno())), 'execution lock changed')
            flat_recheck(state,resume=resume)
            require(rt.active_profile()==previous and get_gate()==gate,'predecessor changed')
            if not resume:
                gate=move_gate(gate,target,True)
            replace_bytes(ENV,old_env,render(pair(target),resume))
            if previous != target:
                switch_path(previous,target)
            require(get_gate()==gate and gate['paused'] and rt.inventory_matches(target),'unsafe launch')
        stopped()
        since = time.time()
        ctl('start',rt.UNIT)
        current = wait_running(target,gate,resume,old_pid,since)
    else:
        current = runtime(target,gate,True)
    flat_recheck(state,resume=resume)
    require(get_gate()==gate and runtime(target,gate,resume)==current,'runtime changed')
    if resume:
        require(reporting(target,current['pid']), 'reporting session closed')
        move_gate(gate,PROFILE,False)


class Standalone:
    def __init__(self):
        self.locked = False

    @contextmanager
    def exclusive(self, expected):
        require(not self.locked,'nested execution')
        with gate_for(pair(PROFILE))._locked(fcntl.LOCK_EX):
            self.locked = True
            try:
                yield
            finally:
                self.locked = False

    def observe(self, expected):
        return self.capture(expected)[0]

    def capture(self, expected):
        action = expected['action']
        require(expected==binding(action,*pair(PROFILE)), 'wrong standalone candidate')
        state = observe_state(action)
        # Every assertion below has a corresponding live observation or prerequisite above.
        verified = dict(demo_account=bool(state['account']), exclusive_controller=bool(state['runtime']['pid']),
                        state_fresh=bool(state['runtime']['started']), no_inflight_submission=bool(state['journal']),
                        protective_management=bool(state['account']), entry_control=bool(state['runtime']['gate']),
                        entry_paused=state['paused'], safe_checkpoint=state['paused'] and 'checkpoint' not in state,
                        journal_consistency=bool(state['journal']), complete_checkpoint='checkpoint' in state,
                        independent_review=bool(state['review']), release_verified=bool(state['review']),
                        rollback_ready='checkpoint' in state, journal_compatibility=bool(state['journal']),
                        prior_release_verified=bool(state['review']), reconciled=bool(state['account'] and state['journal']),
                        operating_window=state['window'], reporting_session=state['session'],
                        runtime_release_verified=state['runtime']['release']==PROFILE.commit)
        return dict(checks={k:verified[k] for k in checks_for(expected)}, evidence_digest=digest(state)), state

    def apply(self, expected, *, state_digest, request_id, fingerprint):
        action=expected['action']
        args=dict(commit_sha=PROFILE.commit,manifest_sha256=PROFILE.manifest,state_digest=state_digest)
        require(self.locked and expected==binding(action,*pair(PROFILE))
                and verify_host_claim(request_id,fingerprint,action,args), 'approved host claim required')
        current,state=self.capture(expected)
        require(all(current['checks'].values()) and digest(dict(expected,**current))==state_digest
                and verify_host_claim(request_id,fingerprint,action,args), 'state changed after claim')
        receipt={}
        if action==SAVE:
            receipt['checkpoint_manifest_sha256']=save_checkpoint(state)
            require(checkpoint()==(state,receipt['checkpoint_manifest_sha256']), 'checkpoint failed')
        elif action==PAUSE:
            move_gate(get_gate(),PROFILE,True)
        elif action in (DEPLOY,RESUME,ROLLBACK):
            change_service(action,state)
        else:
            raise PermissionError('unsupported standalone mutation')
        return dict(receipt,execution_effect=EFFECTS[action],postcondition_verified=True)

# Separately provision this exact override after signed installation. No credential changes.
# Keep the engine trees and broker credential directory read-only.
OVERRIDE = """[Service]
Environment=RECOVER_GOLD_STANDALONE=4c98e9b6fbd1cca8db07e85f04a914c5408c1668
ReadOnlyPaths=
ReadOnlyPaths=/var/lib/recover-trading /etc/recover-trading /opt/recover-gold/clean-releases /opt/recover-gold/review-candidates
ReadWritePaths=
ReadWritePaths=/var/lib/recover-gold-control /var/lib/recover-gold-clean-control /etc/recover-gold /opt/recover-gold
"""
OVERRIDE_PATH = Path('/etc/systemd/system/recover-gold-control.service.d/standalone.conf')


def provider():
    require(os.geteuid()==0 and os.environ.get('RECOVER_GOLD_STANDALONE')==PROFILE.commit,
            'standalone provider not selected')
    require(bounded(OVERRIDE_PATH,4096)==OVERRIDE.encode(), 'standalone unit mismatch')
    registered()
    result=Backend(Standalone(), ROOT/'receipts.sqlite')
    result.reporting=None  # Existing standalone reporting and observer timers own the snapshots.
    return result
