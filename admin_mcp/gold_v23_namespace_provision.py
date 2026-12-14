"""V2.3 configuration and namespace provisioning. No broker or service effects."""
import hashlib,json,os,pwd,stat,subprocess,tempfile
from pathlib import Path

CONFIG=Path('/etc/recover-trading/gold-v23-runtime.json')
DATA=Path('/var/lib/recover-trading/gold-v23-execution')
OLD=Path('/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite')
NAMES=('v23-execution-operational.sqlite','settings.sqlite','v23-tape-operational.sqlite','v23-learning-operational.sqlite')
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
from research.gold_v23.strategy_memory import Ledger
p=json.load(sys.stdin)
scope,_=config_value(p['configuration'])
root=Path(sys.argv[2])
if any(root.iterdir()):raise FileExistsError('empty new namespace required')
os.umask(0o077)
Journal(root/'v23-execution-operational.sqlite',scope)
r=Registry(root/'settings.sqlite',account=scope.account_id,environment=scope.environment,symbol=scope.symbol)
state=r.initialize(initial_modes=p['modes'])
Tape(root/'v23-tape-operational.sqlite',scope)
with Ledger(root/'v23-learning-operational.sqlite',account_id=scope.account_id,environment=scope.environment,symbol=scope.symbol):
    pass
for n in ('v23-execution-operational.sqlite','settings.sqlite','v23-tape-operational.sqlite','v23-learning-operational.sqlite'):
    with closing(sqlite3.connect((root/n).as_uri()+'?mode=ro',uri=True)) as db:
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise RuntimeError('database integrity failed')
print(json.dumps(state,sort_keys=True))
"""


# Use read-only connections rather than Journal/Tape constructors, which take
# write transactions. Registry.snapshot uses its existing scope-checked reader.
READ_EXISTING="""import json,sqlite3,sys
from pathlib import Path
from contextlib import closing
sys.path.insert(0,sys.argv[1])
from research.gold_v23.operational_entry import config_value
from research.gold_v23.execution_contract import canonical
from research.gold_v23.demo_execution import APP_ID as EXEC_ID
from research.gold_v23.live_tape import APP_ID as TAPE_ID
from research.gold_v23.strategy_memory import APP_ID as LEARNING_ID,SCHEMA as LEARNING_SCHEMA
from research.gold_v23.strategy_control import Registry
scope,_=config_value(json.load(sys.stdin))
root=Path(sys.argv[2])
for name,app,query in (
    ('v23-execution-operational.sqlite',EXEC_ID,'SELECT scope FROM state WHERE id=1'),
    ('v23-tape-operational.sqlite',TAPE_ID,'SELECT value FROM scope'),
    ('settings.sqlite',None,None),
    ('v23-learning-operational.sqlite',LEARNING_ID,'SELECT account,environment,symbol FROM scope WHERE id=1')):
    with closing(sqlite3.connect((root/name).as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
            raise ValueError('existing database integrity failed')
        if app is not None:
            wanted=[(scope.account_id,scope.environment,scope.symbol)] if app==LEARNING_ID else [(canonical(scope.__dict__),)]
            if db.execute('PRAGMA application_id').fetchone()[0]!=app or db.execute(query).fetchall()!=wanted:
                raise ValueError('existing database scope mismatch')
            if app==LEARNING_ID and db.execute('PRAGMA user_version').fetchone()!=(LEARNING_SCHEMA,):
                raise ValueError('unsupported learning database schema')
state=Registry(root/'settings.sqlite',account=scope.account_id,
    environment=scope.environment,symbol=scope.symbol).snapshot()
print(json.dumps(state,sort_keys=True))
"""


def reuse_plan(policy,previous,source):
    """Review the existing namespace; never create, migrate or reset it.

    Caller must verify the immediate predecessor's signed policy, full source
    inventory and exclusive maintenance boundary before using this plan to
    provision a release. This function grants no deployment authority.
    """
    raw=configuration(policy)
    if (previous.get('version')!=4 or previous.get('commit')==policy.get('commit')
            or configuration(previous)!=raw):
        raise PermissionError('distinct V2.3 predecessor with identical configuration required')
    owner=pwd.getpwnam('recovertrading')
    root_directory(DATA.parent)
    info=DATA.lstat()
    if (DATA.resolve()!=DATA or not stat.S_ISDIR(info.st_mode)
            or info.st_uid!=owner.pw_uid or info.st_gid!=owner.pw_gid
            or stat.S_IMODE(info.st_mode)!=0o700):
        raise PermissionError('existing private V2.3 namespace required')
    verify_files(DATA,owner)
    verify_config_access(policy)
    acl=acl_snapshot(owner)
    def identities():
        return {name:[(DATA/name).stat().st_dev,(DATA/name).stat().st_ino] for name in NAMES}
    before=identities()
    state=child(READ_EXISTING,[source,DATA],owner,payload=raw)
    settings=state.get('settings',{})
    modes=validate_modes(dict(revision=state.get('revision'),
                              modes={k:v['mode'] for k,v in settings.items()}))
    if any(type(v.get('risk_percent')) is not int or not 1<=v['risk_percent']<=100
           for v in settings.values()):
        raise ValueError('existing strategy risk settings invalid')
    verify_files(DATA,owner)
    if identities()!=before:raise PermissionError('namespace identity changed during review')
    return dict(namespace=str(DATA),namespace_present=True,mode='reuse_existing',
        owner=owner.pw_uid,group=owner.pw_gid,namespace_identity=[info.st_dev,info.st_ino],
        database_names=list(NAMES),database_identities=before,
        configuration_sha256=hashlib.sha256(raw).hexdigest(),acl_before=acl,
        settings=state,modes=modes)


def preserve_existing(policy,previous,source,expected,record):
    """Record exact preservation, never write the existing databases or ACL."""
    if reuse_plan(policy,previous,source)!=expected:
        raise PermissionError('existing V2.3 namespace changed after review')
    from consolidated_staging import _private_write,_sync_dir
    _private_write(record/'v23-namespace-reuse.json',canonical(expected))
    _sync_dir(record)
    return expected['settings']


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
