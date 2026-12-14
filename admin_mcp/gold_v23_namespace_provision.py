"""V2.3 configuration and namespace provisioning. No broker or service effects."""
import hashlib,json,os,pwd,stat,subprocess,tempfile
from pathlib import Path

CONFIG=Path('/etc/recover-trading/gold-v23-runtime.json')
DATA=Path('/var/lib/recover-trading/gold-v23-execution')
OLD=Path('/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite')
NAMES=('v23-execution-operational.sqlite','settings.sqlite','v23-tape-operational.sqlite')
PY='/usr/bin/python3'
FAMILIES={'mark_trend_pullback','mark_swing_continuation','mark_structure_breakout',
          'mark_volatility_expansion','mark_vwap_mean_reversion','mark_opening_range_breakout'}
MODES={'enabled','shadow','disabled'}
READ_POLICY="""import json,sys
sys.path.insert(0,sys.argv[1])
from research.gold_v22.strategy_registry import Registry
print(json.dumps(Registry(sys.argv[2]).snapshot(),sort_keys=True))
"""
INIT="""import json,os,sqlite3,sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0,sys.argv[1])
from research.gold_v23.operational_entry import config_value
from research.gold_v23.demo_execution import Journal
from research.gold_v23.live_tape import Tape
from research.gold_v23.strategy_control import Registry
p=json.load(sys.stdin)
scope,_=config_value(p['configuration'])
root=Path(sys.argv[2])
if any(root.iterdir()):raise FileExistsError('empty new namespace required')
os.umask(0o077)
Journal(root/'v23-execution-operational.sqlite',scope)
r=Registry(root/'settings.sqlite',account=scope.account_id,environment=scope.environment,symbol=scope.symbol)
state=r.initialize(initial_modes=p['modes'])
Tape(root/'v23-tape-operational.sqlite',scope)
for n in ('v23-execution-operational.sqlite','settings.sqlite','v23-tape-operational.sqlite'):
    with closing(sqlite3.connect((root/n).as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise RuntimeError('database integrity failed')
print(json.dumps(state,sort_keys=True))
"""

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def configuration(policy):
    if policy.get('version')!=4:raise ValueError('V2.3 policy required')
    raw=canonical(policy['operating_configuration'])
    if hashlib.sha256(raw).hexdigest()!=policy['configuration_sha256']:raise ValueError('configuration digest mismatch')
    return raw

def validate_modes(snapshot):
    modes=snapshot.get('modes')
    if (not isinstance(modes,dict) or set(modes)!=FAMILIES or any(v not in MODES for v in modes.values())
        or type(snapshot.get('revision')) is not int or snapshot['revision']<0):
        raise ValueError('complete existing strategy modes required')
    return dict(modes)

def child(script,args,owner,*,payload=None):
    r=subprocess.run([PY,'-I','-B','-c',script,*map(str,args)],input=payload,
        user=owner.pw_uid,group=owner.pw_gid,extra_groups=[],
        env={'PATH':'/usr/bin:/bin','LANG':'C'},capture_output=True,timeout=30,check=True)
    return json.loads(r.stdout)

def root_directory(path):
    for item in (*reversed(path.parents),path):
        s=item.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:
            raise PermissionError('protected namespace parent required')

def policy_snapshot(base,owner):
    s=OLD.lstat();parent=OLD.parent.lstat()
    if (OLD.resolve()!=OLD or not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=owner.pw_uid
        or s.st_mode&0o077 or parent.st_uid!=owner.pw_uid or parent.st_mode&0o077):
        raise PermissionError('private existing strategy policy required')
    result=child(READ_POLICY,[base,OLD],owner)
    validate_modes(result)
    return result

def acl_snapshot(owner):
    root_directory(CONFIG.parent)
    # Refuse traversal if any existing sibling could be accessible to the service.
    for path in CONFIG.parent.iterdir():
        if path==CONFIG:continue
        s=path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077:
            raise PermissionError('unexpected credential directory entry')
    if os.path.lexists(CONFIG):
        s=CONFIG.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or s.st_nlink!=1:
            raise PermissionError('protected public configuration required')
    raw=subprocess.check_output(['/usr/bin/getfacl','-c','-n','--',str(CONFIG.parent)],text=True)
    lines=set(x.strip() for x in raw.splitlines() if x.strip())
    base={'user::rwx','group::---','other::---'}
    granted=base|{f'user:{owner.pw_uid}:--x','mask::--x'}
    if lines not in (base,granted):raise PermissionError('unexpected existing configuration ACL')
    return sorted(lines)

def plan(policy,base):
    owner=pwd.getpwnam('recovertrading')
    root_directory(DATA.parent)
    if os.path.lexists(DATA):raise FileExistsError('existing V2.3 namespace requires explicit recovery review')
    raw=configuration(policy)
    snapshot=policy_snapshot(base,owner)
    return dict(owner=owner.pw_uid,group=owner.pw_gid,source_policy=snapshot,modes=validate_modes(snapshot),
                configuration_sha256=hashlib.sha256(raw).hexdigest(),acl_before=acl_snapshot(owner),
                namespace=str(DATA),database_names=list(NAMES),namespace_present=False)

def verify_files(root,owner):
    if set(p.name for p in root.iterdir())!=set(NAMES):raise ValueError('unexpected V2.3 namespace contents')
    for p in root.iterdir():
        s=p.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=owner.pw_uid or s.st_gid!=owner.pw_gid or stat.S_IMODE(s.st_mode)!=0o600:
            raise PermissionError('private V2.3 database required')

def provision(policy,base,target,expected,record):
    if plan(policy,base)!=expected:raise PermissionError('V2.3 provisioning inputs changed')
    owner=pwd.getpwnam('recovertrading')
    from consolidated_staging import _private_write,_sync_dir
    _private_write(record/'v23-acl-before.json',canonical(expected['acl_before']))
    _sync_dir(record)
    temp=Path(tempfile.mkdtemp(prefix='.gold-v23-init-',dir=DATA.parent))
    os.chown(temp,owner.pw_uid,owner.pw_gid);temp.chmod(0o700)
    published=False
    try:
        state=child(INIT,[target,temp],owner,payload=canonical(dict(configuration=policy['operating_configuration'],modes=expected['modes'])))
        if {k:v['mode'] for k,v in state['settings'].items()}!=expected['modes']:raise ValueError('migrated strategy modes differ')
        if state['revision']!=0:raise ValueError('unexpected new policy revision')
        verify_files(temp,owner)
        for p in temp.iterdir():
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            try:
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid!=owner.pw_uid or info.st_nlink!=1:raise PermissionError('database changed before sync')
                os.fsync(fd)
            finally:os.close(fd)
        _sync_dir(temp)
        if policy_snapshot(base,owner)!=expected['source_policy']:raise PermissionError('existing strategy policy changed during preparation')
        if os.path.lexists(DATA):raise FileExistsError('V2.3 namespace appeared during provisioning')
        os.rename(temp,DATA);published=True;_sync_dir(DATA.parent)
        # Grant traversal only, never directory listing or credential-file access.
        if acl_snapshot(owner)!=expected['acl_before']:raise PermissionError('configuration ACL changed during provisioning')
        if f'user:{owner.pw_uid}:--x' not in expected['acl_before']:
            subprocess.run(['/usr/bin/setfacl','-m',f'u:{owner.pw_uid}:--x','--',str(CONFIG.parent)],check=True,timeout=10)
        if f'user:{owner.pw_uid}:--x' not in acl_snapshot(owner):raise PermissionError('configuration traversal not established')
        _private_write(record/'v23-namespace.json',canonical(dict(namespace=str(DATA),settings=state,source_revision=expected['source_policy']['revision'])))
        _sync_dir(record)
        return state
    finally:
        # On uncertainty preserve published namespace and durable plan; never overwrite it.
        if not published:
            import shutil
            shutil.rmtree(temp)

def verify_config_access(policy):
    owner=pwd.getpwnam('recovertrading')
    raw=configuration(policy)
    info=CONFIG.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=0
        or info.st_gid!=owner.pw_gid or stat.S_IMODE(info.st_mode)!=0o640):
        raise PermissionError('private root-owned service-readable V2.3 configuration required')
    script='import hashlib,json,sys;from pathlib import Path;print(json.dumps(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest()))'
    if child(script,[CONFIG],owner)!=hashlib.sha256(raw).hexdigest():
        raise PermissionError('V2.3 service configuration readback mismatch')
