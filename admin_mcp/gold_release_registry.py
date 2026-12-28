"""Protected Gold-only review registry. Registration is not approval or activation."""
import hashlib
import json
import os
import re
import stat
import time
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.exceptions import InvalidSignature
from vm_release import trusted

POLICY=Path("/etc/recover-admin-v2/gold-release-policy.json")
BASE_ROOT=Path("/opt/recover-gold/releases")
STAGING_ROOT=Path("/opt/recover-gold/review-candidates")
ADMIN_BINDING_POLICY=Path("/etc/recover-admin-v2/gold-admin-envelope-policy.json")
DOMAIN=b"recover-gold-demo-release-review-v1\0"
COMPOSITE_DOMAIN=b"recover-gold-demo-composite-review-v1\0"
OPERATIONAL_REVIEW_DOMAIN=b"recover-gold-operational-review-v1\0"
OVERLAY_PATHS={"recover_trading/gold_v2_mark_runtime.py","recover_trading/gold_runtime_gate.py","tests/test_gold_runtime_gate_integration.py"}
PATCH_PATHS={"recover_trading/gold_v2_episode.py","recover_trading/gold_v2_recovery.py","tests/test_gold_precision_recovery.py"}
AMENDMENT_PATHS={"recover_trading/gold_v2_mark_controller.py","tests/test_gold_v21_management_short_window.py"}
# Exact additional review profile. No runtime authority follows from matching
# this inventory: the protected signed policy and independent operational
# review remain mandatory. The original two-file profile remains intact.
COMBINED_REVIEW_POLICY = {
    "version": 3,
    "symbol": "XAUTUSD",
    "environment": "demo",
    "commit": "bfb51cca0349ed4739e640957e09fbd35f5791a4",
    "manifest_sha256": "65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da",
    "base_release": "gold-v21-consolidated-4422498a56fee8713768d7057044a57022b87a2a",
    "base_manifest_sha256": "4420b279a291aad87a9a680981e190ff792b53f4603cd3c51be3012a0a9b8517",
    "base_composite_commit": "4422498a56fee8713768d7057044a57022b87a2a",
    "patch_blobs": {
        "recover_trading/gold_v2_mark_controller.py": "4deebe63461c087f0a258c03dd3c0bd653e72862",
        "tests/test_gold_v21_management_short_window.py": "07e2857ba09d34b8c33cefcce70858d9a3d47ba1",
        "recover_trading/gold_v2_episode.py": "1603dca42eb63c300b466603fc618a8624bfd91c",
        "recover_trading/gold_v2_controller.py": "27f212be403a742fce5885bbd8472a425c454fa3",
        "tests/test_gold_v2_episode.py": "24b6f21f55c50641f1000b56b3b9cb884c74e15d"
    },
    "public_key_sha256": None
}

# Exact chained amendment, not an authorization to install or resume.
FLAT_HISTORY_REVIEW_POLICY = {
    "version": 3,
    "symbol": "XAUTUSD",
    "environment": "demo",
    "commit": "f6950d60adebae02bc16f08b37afb90bc3046d1c",
    "manifest_sha256": "2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb",
    "base_release": "gold-v21-consolidated-bfb51cca0349ed4739e640957e09fbd35f5791a4",
    "base_manifest_sha256": "65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da",
    "base_composite_commit": "bfb51cca0349ed4739e640957e09fbd35f5791a4",
    "patch_blobs": {
        "recover_trading/gold_v2_controller.py": "1bee3bcde5eee0d395cd99f738552e0da14a118e",
        "recover_trading/gold_v2_episode.py": "0e3b9fb9f1fef56c6720980577bc79df30da6838",
        "tests/test_gold_v2_episode.py": "ccc6f525238b15ba569dd6ba49defea2b39cde2e"
    },
    "public_key_sha256": None
}

V22_REVIEW_POLICY = {
    "version": 3,
    "symbol": "XAUTUSD",
    "environment": "demo",
    "commit": "ded6a33ed8b62b93844738b9754e304b5309fed8",
    "manifest_sha256": "641a8925f2d5c6e1085c996ce79be0ff49215e0d4627c68c7c9c1563c794a73f",
    "base_release": "gold-v21-consolidated-f6950d60adebae02bc16f08b37afb90bc3046d1c",
    "base_manifest_sha256": "2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb",
    "base_composite_commit": "f6950d60adebae02bc16f08b37afb90bc3046d1c",
    "patch_blobs": {
        "recover_trading/broker.py": "f499956d6468e9115ea6e29a80e8a3a1f83d8588",
        "recover_trading/gold_v22_entry_policy.py": "27d1429f5266913f76d968c0aeaddd1c3ae2ef6b",
        "recover_trading/gold_v2_controller.py": "357275c8cfc092f3caa66eca511a364aa844d756",
        "recover_trading/gold_v2_entry_hours.py": "9a96349437fe03662aa0d60f8af1390bdb5e92c4",
        "recover_trading/gold_v2_hybrid_worker.py": "b6accb5e8e713c4f44f2fa4859909d183d219295",
        "recover_trading/gold_v2_mark_controller.py": "ed1e99f73c33b989e11ea99c50ea30d480606dee",
        "recover_trading/gold_v2_mark_hybrid.py": "be9045fae6eabe5f1abab47a7133781e902ca7d7",
        "recover_trading/gold_v2_mark_runtime.py": "ccf8c48aeb479e11454d15a097ed437eb802323d",
        "recover_trading/lifecycle.py": "cee1325e5e0290f1bcc0d648fb62e9775e03b339",
        "recover_trading/management_executor.py": "c0a924f261e2e6106e831a1d9ce5cf402d6d78db",
        "research/gold_v22/shadow_pipeline.py": "5db4d8579bc7ca55aa2f037b373c6161f2d8f712",
        "research/gold_v22/signal_hypotheses.py": "c9b64aa92337a9db1745d8d30557ac433658dced",
        "research/gold_v22/strategy_registry.py": "de2532ea98b4bdfdb17be1d7c46b96f0d183005f",
        "tests/test_gold_v22_policy_integration.py": "d2473c7f13572126ff953b510da5742549e5431f",
        "tests/test_gold_v22_shadow_pipeline.py": "bb0be05593c9fb84d6f202be75130059e6824cea",
        "tests/test_gold_v2_controller.py": "04a5eeaf8054533eabb467948666b479507ece21"
    },
    "public_key_sha256": None
}


ACTIVE_V22_REVIEW_POLICY = dict(V22_REVIEW_POLICY,
    commit='ed569713e8bf5051ee73f082f7fade094bb7cd12',
    manifest_sha256='1fc330360efb6a987518944386a0a22ec00d4b4edede67b7fd2da04d8a6dff8f',
    patch_blobs=dict(V22_REVIEW_POLICY['patch_blobs'], **{
        'tests/test_gold_v2_end_to_end.py':'d479e9c1018f4c19f80504c481c62e30818370f9'}))

# Immediate rollback is the running V2.2 package, not its historical f695
# provenance baseline. The unsigned manifest retains that original provenance.
ADAPTIVE_SL_REVIEW_POLICY = {
    'version':3,'symbol':'XAUTUSD','environment':'demo',
    'commit':'90b612e2d90b2b1dafd39d08e0032704ecaddc8d',
    'manifest_sha256':'053894fecc8477fea6ebea4b5565e10088b69ab69c95459146189664abcfcbb2',
    'base_release':'gold-v21-consolidated-ed569713e8bf5051ee73f082f7fade094bb7cd12',
    'base_manifest_sha256':'1fc330360efb6a987518944386a0a22ec00d4b4edede67b7fd2da04d8a6dff8f',
    'base_composite_commit':'ed569713e8bf5051ee73f082f7fade094bb7cd12',
    'patch_blobs':{
        'recover_trading/gold_v2_management_adapter.py':'707621b0835af9b1103a01caec06199b627a69c0',
        'recover_trading/gold_v2_mark_controller.py':'a56a5e402f5003e82394d80f5c0016e88e3311ba',
        'tests/test_gold_v21_management_window.py':'150a5e8f0aeb369a565f6c2b06bb834632a1dbf1',
        'tests/test_gold_v2_management_adapter.py':'bd7183c57b102599ced5884eea4fda20d22d6d56'},
    'public_key_sha256':None}
SIX_STRATEGY_REVIEW_POLICY = {'base_composite_commit': '90b612e2d90b2b1dafd39d08e0032704ecaddc8d',
 'base_manifest_sha256': '053894fecc8477fea6ebea4b5565e10088b69ab69c95459146189664abcfcbb2',
 'base_release': 'gold-v21-consolidated-90b612e2d90b2b1dafd39d08e0032704ecaddc8d',
 'commit': '9e200ea60122aea8000f8d0bc6677ffaaddda4ea',
 'environment': 'demo',
 'manifest_sha256': '6a5608ed2295026992ccf63b0618e17e8fb52b671e05884056392cf69554f6ba',
 'patch_blobs': {'recover_trading/gold_v21_scoring.py': '55186b1d6fe14e9e85ba07baa052280104f589b8',
                 'recover_trading/gold_v22_entry_policy.py': '705f124b66e55648de6bb64cffad26751b84f733',
                 'recover_trading/gold_v2_mark_hybrid.py': '5b347e0db4b5e6d161caba8bb601ea9f18c7013a',
                 'recover_trading/gold_v2_mark_runtime.py': '419cd7867657d3362f3cd524e3b5966eee715425',
                 'research/gold_v22/strategy_registry.py': 'd231512deb8195a9a58fde601a292499799fae92',
                 'tests/test_gold_v22_policy_integration.py': 'd1cb2be3f257f1af99c041d61f91e94599c4c063',
                 'tests/test_gold_v22_six_strategy.py': 'bd3f42e4a0d92c4aa8d8fa2c1a0fd06965b6c3fe'},
 'public_key_sha256': None,
 'symbol': 'XAUTUSD',
 'version': 3}
VOLATILITY_ADVISORY_REVIEW_POLICY = {
    "base_composite_commit": "9e200ea60122aea8000f8d0bc6677ffaaddda4ea",
    "base_manifest_sha256": "6a5608ed2295026992ccf63b0618e17e8fb52b671e05884056392cf69554f6ba",
    "base_release": "gold-v21-consolidated-9e200ea60122aea8000f8d0bc6677ffaaddda4ea",
    "commit": "f06fcbc5920dce1a34ddff94bbccb153be89ec6b",
    "environment": "demo",
    "manifest_sha256": "46662372c062b7142c5a708231a415c69e4b9bfa726191a2480029d45bf1ecd7",
    "patch_blobs": {
        "recover_trading/gold_v2_mark_hybrid.py": "ad3d2ac551c64f798009dc2936cbc7eb2a6d5c13",
        "recover_trading/gold_v2_mark_model.py": "6c53879273486e4ba7dc4938df347f1ac1df0527",
        "tests/test_gold_v22_volatility_advisory.py": "9ec6d4e349afe35ea1f731ea71b9c0699982258b"
    },
    "public_key_sha256": None,
    "symbol": "XAUTUSD",
    "version": 3
}
V22_REVIEW_PROFILES=(V22_REVIEW_POLICY,ACTIVE_V22_REVIEW_POLICY,ADAPTIVE_SL_REVIEW_POLICY,SIX_STRATEGY_REVIEW_POLICY,VOLATILITY_ADVISORY_REVIEW_POLICY)


def v22_review_policy(p):
    return any(p==profile for profile in V22_REVIEW_PROFILES)


def v22_scope(commit,manifest):
    return any((commit,manifest)==(p['commit'],p['manifest_sha256']) for p in V22_REVIEW_PROFILES)


def current_exposure_policy(p):
    """Preserve the reviewed flat-history reporting policy for its exact child."""
    return p == FLAT_HISTORY_REVIEW_POLICY or v22_review_policy(p) or (type(p) is dict and p.get("version")==4 and validate_v23_policy(p,p["commit"],p["manifest_sha256"])==p)


def amendment_paths(p):
    for profile in V22_REVIEW_PROFILES:
        if p.get('commit')==profile['commit']:
            if p!=profile:raise ValueError('exact V2.2 review profile required')
            return set(profile['patch_blobs'])
    if p.get("commit") == FLAT_HISTORY_REVIEW_POLICY["commit"]:
        if p != FLAT_HISTORY_REVIEW_POLICY:
            raise ValueError("exact flat history review profile required")
        return set(FLAT_HISTORY_REVIEW_POLICY["patch_blobs"])
    if p.get("commit") == COMBINED_REVIEW_POLICY["commit"]:
        if p != COMBINED_REVIEW_POLICY:
            raise ValueError("exact combined review profile required")
        return set(COMBINED_REVIEW_POLICY["patch_blobs"])
    return AMENDMENT_PATHS

def hex_value(value,size):
    if type(value) is not str or not re.fullmatch("[0-9a-f]{"+str(size)+"}",value):
        raise ValueError("invalid release digest")
    return value

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def blob(raw):
    return hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("duplicate JSON key")
        result[k]=v
    return result

def decode(raw):
    return json.loads(raw,object_pairs_hook=unique)

def protected_directory(path):
    for p in (*reversed(path.parents),path):
        info=p.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022:
            raise PermissionError("protected directory required")
    return path

def bounded(path, limit, trust=trusted):
    path=trust(path)
    if path.stat().st_size>limit:raise ValueError("bounded file required")
    with path.open("rb") as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError("bounded file required")
    return raw

def source_path(name):
    if type(name) is not str or not re.fullmatch(r"(?:recover_trading|tradebot|tests)/(?:[A-Za-z0-9_]+/)*[A-Za-z0-9_]+\.py",name):
        raise ValueError("invalid source path")
    return name

V23_BASE_COMMIT='f06fcbc5920dce1a34ddff94bbccb153be89ec6b'
V23_BASE_MANIFEST='46662372c062b7142c5a708231a415c69e4b9bfa726191a2480029d45bf1ecd7'
V23_MANIFEST='gold-v23-runtime-manifest.json'


def v23_path(name):
    if (type(name) is not str or not re.fullmatch(r'research/gold_v23/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_.-]+\.(?:py|json|md|js|css|html)',name)
            or any(part in ('.','..') for part in name.split('/'))):
        raise ValueError('invalid V2.3 source path')
    return name


def validate_v23_policy(p,commit,manifest_digest):
    fields={'version','symbol','environment','commit','manifest_sha256','base_release',
        'base_manifest_sha256','base_composite_commit','patch_blobs','public_key_sha256',
        'operating_configuration','configuration_sha256'}
    if (type(p) is not dict or set(p) not in (fields,fields|{'predecessor'}) or type(p['version']) is not int or p['version']!=4
            or p['symbol']!='XAUTUSD' or p['environment']!='demo' or p['public_key_sha256'] is not None):
        raise ValueError('existing Admin envelope Gold V2.3 policy required')
    if hex_value(p['commit'],40)!=commit or hex_value(p['manifest_sha256'],64)!=manifest_digest:
        raise PermissionError('candidate not provisioned')
    if (commit==V23_BASE_COMMIT or p['base_release']!='gold-v21-consolidated-'+V23_BASE_COMMIT
            or p['base_composite_commit']!=V23_BASE_COMMIT or p['base_manifest_sha256']!=V23_BASE_MANIFEST):
        raise ValueError('exact original Gold integrity baseline required')
    if 'predecessor' in p:
        q=p['predecessor']
        if type(q) is not dict or set(q)!={'commit','manifest_sha256','admin_commit','admin_manifest_sha256','sequence'}:
            raise ValueError('exact signed V2.3 predecessor binding required')
        old=hex_value(q['commit'],40);md=hex_value(q['manifest_sha256'],64)
        hex_value(q['admin_commit'],40);hex_value(q['admin_manifest_sha256'],64)
        if (old in (commit,V23_BASE_COMMIT) or md in (manifest_digest,V23_BASE_MANIFEST)
                or type(q['sequence']) is not int or not 0<q['sequence']<2**63):
            raise ValueError('distinct immediate V2.3 predecessor required')
    patches=p['patch_blobs']
    required={'research/gold_v23/'+n for n in ('operational_entry.py','operational_runtime.py','demo_execution.py','strategy_control.py','live_tape.py')}
    if type(patches) is not dict or not required<=set(patches) or not 1<=len(patches)<=338:
        raise ValueError('complete V2.3 additions required')
    for name,h in patches.items():v23_path(name);hex_value(h,40)
    cfg=p['operating_configuration']
    if (type(cfg) is not dict or set(cfg)!={'version','environment','symbol','account_id','product_id','model'}
            or cfg['version']!='gold-v23-operational.1' or cfg['environment']!='delta_india_demo' or cfg['symbol']!='XAUTUSD'
            or type(cfg['account_id']) is not str or not re.fullmatch('[1-9][0-9]*',cfg['account_id'])
            or cfg['account_id']=='26679287' or type(cfg['product_id']) is not int or cfg['product_id']<=0
            or type(cfg['model']) is not dict or cfg['model'].get('environment')!='delta_india_demo'
            or cfg['model'].get('symbol')!='XAUTUSD' or cfg['model'].get('leverage')!=20
            or set(cfg['model'])!={'environment','symbol','initial_equity','risk_fraction','margin_fraction','leverage','tick','contract_units','max_contracts','commission_bps','half_spread_bps','slippage_bps','funding_bps_per_8h','history_bars'}):
        raise ValueError('public demo operating configuration required')
    config_raw=json.dumps(cfg,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    if len(config_raw)>65536 or sha(config_raw)!=hex_value(p['configuration_sha256'],64):
        raise ValueError('operating configuration digest mismatch')
    return p


def transition_prior(p):
    """The immediate transition source is not the immutable integrity base."""
    validate_policy(p,p['commit'],p['manifest_sha256'])
    q=p.get('predecessor') if p['version']==4 else None
    if q is not None:return q['commit'],q['manifest_sha256']
    return p['base_composite_commit'],p['base_manifest_sha256']


def v23_scope(commit,manifest,*,policy_path=None,trust=trusted):
    """Only the existing protected provisioned policy selects this entrypoint.

    A matching policy is not a signature or activation receipt. The registry,
    operational review and installer retain those independent responsibilities.
    """
    path=POLICY if policy_path is None else Path(policy_path)
    try:p=decode(bounded(path,65536,trust))
    except FileNotFoundError:return False
    if p.get('version')!=4:return False
    validate_v23_policy(p,p['commit'],p['manifest_sha256'])
    current=(p['commit'],p['manifest_sha256'])
    predecessor=p.get('predecessor')
    return (commit,manifest)==current or (predecessor is not None and
        (commit,manifest)==(predecessor['commit'],predecessor['manifest_sha256']))


def verify_v23_package(base,candidate,p,*,trust=trusted):
    validate_v23_policy(p,p['commit'],p['manifest_sha256'])
    base=Path(base);candidate=Path(candidate)
    oldraw=bounded(base/'gold-v22-runtime-manifest.json',65536,trust)
    raw=bounded(candidate/V23_MANIFEST,262144,trust)
    if sha(oldraw)!=V23_BASE_MANIFEST or sha(raw)!=p['manifest_sha256']:
        raise ValueError('V2.3 manifest digest mismatch')
    old,new=decode(oldraw),decode(raw)
    expected=dict(schema_version=1,state='unsigned_operational_review_only',source_commit=p['commit'],
        base_source_commit=V23_BASE_COMMIT,base_manifest_sha256=V23_BASE_MANIFEST,
        symbol='XAUTUSD',environment='demo',entrypoint='research.gold_v23.operational_entry',
        configuration_sha256=p['configuration_sha256'],
        dependencies=dict(python='3.11-3.13',sqlite_min='3.24.0',websockets='15.0.1'))
    if (old.get('candidate_source_commit')!=V23_BASE_COMMIT or old.get('symbol')!='XAUTUSD'
            or old.get('scope')!='demo_only' or type(new) is not dict or set(new)!=set(expected)|{'sha256'}
            or any(type(new[k]) is not type(v) or new[k]!=v for k,v in expected.items())):
        raise ValueError('V2.3 release binding mismatch')
    before,after=old['sha256'],new['sha256'];paths=set(p['patch_blobs'])
    if (type(before) is not dict or len(before)!=174 or type(after) is not dict or len(after)>512
            or set(after)!=set(before)|paths or set(before)&paths
            or any(after[n]!=h for n,h in before.items())):
        raise ValueError('deployed baseline must remain unchanged')
    for location,inventory,manifest_name in ((base,before,'gold-v22-runtime-manifest.json'),(candidate,after,V23_MANIFEST)):
        for name,h in inventory.items():
            path=v23_path(name) if name in paths else (name if name in {'research/gold_v22/'+n for n in ('strategy_registry.py','shadow_pipeline.py','signal_hypotheses.py')} else source_path(name))
            data=bounded(location/path,2*1024*1024,trust)
            if sha(data)!=hex_value(h,64):raise ValueError('V2.3 source digest mismatch')
            if location==candidate and name in paths and blob(data)!=p['patch_blobs'][name]:
                raise ValueError('V2.3 source object mismatch')
        actual=set()
        for entry in location.rglob('*'):
            if entry.is_symlink():raise ValueError('release symlink forbidden')
            if entry.is_file():actual.add(entry.relative_to(location).as_posix())
            elif not entry.is_dir():raise ValueError('regular release inventory required')
        if actual!=set(inventory)|{manifest_name}:raise ValueError('unlisted V2.3 release file')
    return raw,len(before),len(after)


def validate_policy(p,commit,manifest_digest):
    if type(p) is dict and type(p.get("version")) is int and p["version"]==4:
        return validate_v23_policy(p,commit,manifest_digest)
    if type(p) is dict and type(p.get("version")) is int and p["version"]==3:
        return validate_amendment_policy(p,commit,manifest_digest)
    fields={"version","symbol","environment","commit","manifest_sha256","base_release","base_manifest_sha256","patch_blobs","public_key_sha256"}
    if type(p) is not dict or type(p.get("version")) is not int or p["version"] not in (1,2):
        raise ValueError("invalid Gold release policy")
    if p["version"]==2:fields|={"recovery_commit","recovery_review_manifest_sha256","runtime_overlay_blobs"}
    if set(p)!=fields:raise ValueError("invalid Gold release policy fields")
    if p["symbol"]!="XAUTUSD" or p["environment"]!="demo":
        raise ValueError("Gold demo policy required")
    if hex_value(p["commit"],40)!=commit or hex_value(p["manifest_sha256"],64)!=manifest_digest:
        raise PermissionError("candidate not provisioned")
    if not re.fullmatch(r"gold-v21-[a-z0-9-]{1,80}",p["base_release"]):
        raise ValueError("invalid baseline")
    hex_value(p["base_manifest_sha256"],64)
    if type(p["patch_blobs"]) is not dict or set(p["patch_blobs"])!=PATCH_PATHS:
        raise ValueError("exact recovery patch required")
    for v in p["patch_blobs"].values():hex_value(v,40)
    if p["version"]==2:
        hex_value(p["recovery_commit"],40)
        hex_value(p["recovery_review_manifest_sha256"],64)
        if type(p["runtime_overlay_blobs"]) is not dict or set(p["runtime_overlay_blobs"])!=OVERLAY_PATHS:
            raise ValueError("exact runtime overlay required")
        for v in p["runtime_overlay_blobs"].values():hex_value(v,40)
    if p["public_key_sha256"] is not None:hex_value(p["public_key_sha256"],64)
    return p

def validate_amendment_policy(p,commit,manifest_digest):
    fields={"version","symbol","environment","commit","manifest_sha256","base_release",
            "base_manifest_sha256","base_composite_commit","patch_blobs","public_key_sha256"}
    if set(p)!=fields or p["symbol"]!="XAUTUSD" or p["environment"]!="demo":
        raise ValueError("invalid Gold amendment policy")
    if hex_value(p["commit"],40)!=commit or hex_value(p["manifest_sha256"],64)!=manifest_digest:
        raise PermissionError("candidate not provisioned")
    base=hex_value(p["base_composite_commit"],40)
    if p["base_release"]!="gold-v21-consolidated-"+base or base==commit:
        raise ValueError("exact prior composite release required")
    hex_value(p["base_manifest_sha256"],64)
    if type(p["patch_blobs"]) is not dict or set(p["patch_blobs"])!=amendment_paths(p):
        raise ValueError("exact management amendment required")
    for v in p["patch_blobs"].values():hex_value(v,40)
    if p["public_key_sha256"] is not None:
        raise ValueError("existing Admin envelope required")
    return p

def verify_amendment_package(base,candidate,p,*,trust=trusted):
    """Verify a narrow amendment against the exact prior inventory."""
    if p.get("version")==4:return verify_v23_package(base,candidate,p,trust=trust)
    validate_amendment_policy(p,p["commit"],p["manifest_sha256"])
    paths=amendment_paths(p)
    if p in (ADAPTIVE_SL_REVIEW_POLICY,SIX_STRATEGY_REVIEW_POLICY,VOLATILITY_ADVISORY_REVIEW_POLICY):
        return verify_adaptive_sl_package(base,candidate,p,trust=trust)
    if p in (V22_REVIEW_POLICY,ACTIVE_V22_REVIEW_POLICY):
        return verify_v22_package(base,candidate,p,trust=trust)
    if p==FLAT_HISTORY_REVIEW_POLICY:
        return verify_flat_history_package(base,candidate,p,trust=trust)
    oldraw=bounded(base/"composite-review-manifest.json",65536,trust)
    raw=bounded(candidate/"management-amendment-manifest.json",65536,trust)
    if sha(oldraw)!=p["base_manifest_sha256"] or sha(raw)!=p["manifest_sha256"]:
        raise ValueError("amendment manifest digest mismatch")
    old,new=decode(oldraw),decode(raw)
    if (old.get("runtime_overlay_commit")!=p["base_composite_commit"]
            or old.get("symbol")!="XAUTUSD" or old.get("scope")!="demo_only"):
        raise ValueError("prior composite identity mismatch")
    expected=dict(schema_version=1,state="unsigned_management_amendment_review_only",
        symbol="XAUTUSD",scope="demo_only",base_composite_commit=p["base_composite_commit"],
        base_composite_manifest_sha256=p["base_manifest_sha256"],review_commit=p["commit"],
        management_amendment_blobs=p["patch_blobs"],signature_verified=False,
        deployment_authorized=False,execution_effect="none")
    if (type(new) is not dict or set(new)!=set(expected)|{"review_reference","review_evidence_sha256","sha256"}
            or any(type(new[k]) is not type(v) or new[k]!=v for k,v in expected.items())):
        raise ValueError("amendment manifest binding mismatch")
    hex_value(new["review_evidence_sha256"],64)
    if type(new["review_reference"]) is not str or not re.fullmatch(r"PR #[1-9][0-9]*",new["review_reference"]):
        raise ValueError("invalid source review reference")
    before,after=old["sha256"],new["sha256"]
    if any(type(x) is not dict or not 1<=len(x)<=512 for x in (before,after)):
        raise ValueError("invalid amendment inventory")
    if set(after)!=set(before)|paths or {k for k in after if after[k]!=before.get(k)}!=paths:
        raise ValueError("unexpected amendment changes")
    for name,h in before.items():
        if sha(bounded(base/source_path(name),2*1024*1024,trust))!=hex_value(h,64):
            raise ValueError("prior file mismatch")
    for name,h in after.items():
        payload=bounded(candidate/source_path(name),2*1024*1024,trust)
        if sha(payload)!=hex_value(h,64):raise ValueError("candidate file mismatch")
        if name in paths and blob(payload)!=p["patch_blobs"][name]:
            raise ValueError("amendment blob mismatch")
    for location,inventory,manifest_name in ((base,before,'composite-review-manifest.json'),
            (candidate,after,'management-amendment-manifest.json')):
        actual=set()
        for path in location.rglob('*'):
            if path.is_symlink():raise ValueError('symlink forbidden')
            if path.is_file():actual.add(path.relative_to(location).as_posix())
            elif not path.is_dir():raise ValueError('unexpected file type')
        if actual!=set(inventory)|{manifest_name}:raise ValueError('unlisted amendment pair file')
    return raw,len(before),len(after)

def verify_v22_package(base,candidate,p,*,trust=trusted):
    """Exact additive V2.2 inventory; existing Admin trust remains mandatory."""
    if p not in (V22_REVIEW_POLICY,ACTIVE_V22_REVIEW_POLICY):raise PermissionError("unapproved V2.2 profile")
    oldname='flat-history-review-manifest.json';newname='gold-v22-runtime-manifest.json'
    oldraw=bounded(base/oldname,65536,trust);raw=bounded(candidate/newname,65536,trust)
    if sha(oldraw)!=p['base_manifest_sha256'] or sha(raw)!=p['manifest_sha256']:
        raise ValueError('V2.2 manifest digest mismatch')
    old,new=decode(oldraw),decode(raw)
    expected=dict(schema_version=1,state='unsigned_offline_review_only',symbol='XAUTUSD',scope='demo_only',
        base_release=p['base_release'],base_manifest_sha256=p['base_manifest_sha256'],
        candidate_source_commit=p['commit'],changed_paths=sorted(p['patch_blobs']),
        signature_verified=False,deployment_authorized=False)
    if (old.get('candidate_source_commit')!=p['base_composite_commit']
            or old.get('symbol')!='XAUTUSD' or old.get('scope')!='demo_only'
            or set(new)!=set(expected)|{'sha256'}
            or any(type(new[k]) is not type(v) or new[k]!=v for k,v in expected.items())):
        raise ValueError('V2.2 manifest binding mismatch')
    before,after=old['sha256'],new['sha256'];paths=set(p['patch_blobs'])
    if (type(before) is not dict or type(after) is not dict or len(before)!=166 or len(after)!=172
            or set(after)!=set(before)|paths or {k for k in after if after[k]!=before.get(k)}!=paths):
        raise ValueError('unexpected V2.2 inventory')
    research={'research/gold_v22/'+n for n in ('strategy_registry.py','signal_hypotheses.py','shadow_pipeline.py')}
    for location,inventory,name in ((base,before,oldname),(candidate,after,newname)):
        actual=set()
        for entry in location.rglob('*'):
            if entry.is_symlink():raise ValueError('symlink forbidden')
            if entry.is_file():actual.add(entry.relative_to(location).as_posix())
            elif not entry.is_dir():raise ValueError('unexpected file type')
        if actual!=set(inventory)|{name}:raise ValueError('unlisted V2.2 file')
        for filename,digest in inventory.items():
            if filename not in research:source_path(filename)
            payload=bounded(location/filename,2*1024*1024,trust)
            if sha(payload)!=hex_value(digest,64):raise ValueError('V2.2 file mismatch')
            if location==candidate and filename in paths and blob(payload)!=p['patch_blobs'][filename]:
                raise ValueError('V2.2 blob mismatch')
    return raw,len(before),len(after)


def verify_adaptive_sl_package(base,candidate,p,*,trust=trusted):
    """Verify an exact chained V2.2 inventory against its immediate rollback pair."""
    if p not in (ADAPTIVE_SL_REVIEW_POLICY,SIX_STRATEGY_REVIEW_POLICY,VOLATILITY_ADVISORY_REVIEW_POLICY):raise PermissionError('unapproved V2.2 successor profile')
    if p==VOLATILITY_ADVISORY_REVIEW_POLICY:
        prior=SIX_STRATEGY_REVIEW_POLICY
    else:
        prior=ADAPTIVE_SL_REVIEW_POLICY if p==SIX_STRATEGY_REVIEW_POLICY else ACTIVE_V22_REVIEW_POLICY
    if (p['base_composite_commit'],p['base_manifest_sha256'])!=(prior['commit'],prior['manifest_sha256']):
        raise PermissionError('adaptive SL rollback identity mismatch')
    name='gold-v22-runtime-manifest.json'
    oldraw=bounded(base/name,65536,trust);raw=bounded(candidate/name,65536,trust)
    if sha(oldraw)!=p['base_manifest_sha256'] or sha(raw)!=p['manifest_sha256']:
        raise ValueError('adaptive SL manifest digest mismatch')
    old,new=decode(oldraw),decode(raw)
    inherited=set(prior['patch_blobs'])
    if p in (SIX_STRATEGY_REVIEW_POLICY,VOLATILITY_ADVISORY_REVIEW_POLICY):
        inherited |= set(ACTIVE_V22_REVIEW_POLICY['patch_blobs'])
    if p==VOLATILITY_ADVISORY_REVIEW_POLICY:
        inherited |= set(ADAPTIVE_SL_REVIEW_POLICY['patch_blobs'])
    for doc,identity,paths in ((old,prior,inherited),
            (new,p,inherited|set(p['patch_blobs']))):
        expected=dict(schema_version=1,state='unsigned_offline_review_only',symbol='XAUTUSD',scope='demo_only',
            base_release=ACTIVE_V22_REVIEW_POLICY['base_release'],base_manifest_sha256=ACTIVE_V22_REVIEW_POLICY['base_manifest_sha256'],
            candidate_source_commit=identity['commit'],changed_paths=sorted(paths),
            signature_verified=False,deployment_authorized=False)
        if (type(doc) is not dict or set(doc)!=set(expected)|{'sha256'}
                or any(type(doc[k]) is not type(v) or doc[k]!=v for k,v in expected.items())):
            raise ValueError('adaptive SL manifest binding mismatch')
    before,after=old['sha256'],new['sha256'];paths=set(p['patch_blobs'])
    additions={'tests/test_gold_v22_six_strategy.py'} if p==SIX_STRATEGY_REVIEW_POLICY else set()
    prior_count=172
    if p==VOLATILITY_ADVISORY_REVIEW_POLICY:
        additions={'tests/test_gold_v22_volatility_advisory.py'}
        prior_count=173
    if (type(before) is not dict or type(after) is not dict or len(before)!=prior_count or len(after)!=prior_count+len(additions)
            or set(after)-set(before)!=additions or set(before)-set(after)
            or {n for n in after if before.get(n)!=after[n]}!=paths):
        raise ValueError('unexpected adaptive SL inventory change')
    research={'research/gold_v22/'+n for n in ('strategy_registry.py','signal_hypotheses.py','shadow_pipeline.py')}
    for location,inventory in ((base,before),(candidate,after)):
        actual=set()
        for entry in location.rglob('*'):
            if entry.is_symlink():raise ValueError('symlink forbidden')
            if entry.is_file():actual.add(entry.relative_to(location).as_posix())
            elif not entry.is_dir():raise ValueError('unexpected file type')
        if actual!=set(inventory)|{name}:raise ValueError('unlisted adaptive SL file')
        for filename,digest in inventory.items():
            if filename not in research:source_path(filename)
            payload=bounded(location/filename,2*1024*1024,trust)
            if sha(payload)!=hex_value(digest,64):raise ValueError('adaptive SL file mismatch')
            if location==candidate and filename in paths and blob(payload)!=p['patch_blobs'][filename]:
                raise ValueError('adaptive SL blob mismatch')
    return raw,len(before),len(after)


def verify_flat_history_package(base,candidate,p,*,trust=trusted):
    """Verify only the exact new Gold demo review; never authorize deployment."""
    if p != FLAT_HISTORY_REVIEW_POLICY:
        raise PermissionError("unapproved flat history profile")
    oldname="management-amendment-manifest.json"
    newname="flat-history-review-manifest.json"
    oldraw=bounded(base/oldname,65536,trust)
    raw=bounded(candidate/newname,65536,trust)
    if sha(oldraw)!=p["base_manifest_sha256"] or sha(raw)!=p["manifest_sha256"]:
        raise ValueError("flat history manifest digest mismatch")
    old,new=decode(oldraw),decode(raw)
    if (old.get("review_commit")!=p["base_composite_commit"]
            or old.get("symbol")!="XAUTUSD" or old.get("scope")!="demo_only"
            or old.get("state")!="unsigned_management_amendment_review_only"):
        raise ValueError("flat history baseline identity mismatch")
    expected=dict(schema_version=1,state="unsigned_offline_review_only",
        symbol="XAUTUSD",scope="demo_only",base_release=p["base_release"],
        base_manifest_sha256=p["base_manifest_sha256"],
        candidate_source_commit=p["commit"],changed_paths=sorted(p["patch_blobs"]),
        signature_verified=False,deployment_authorized=False)
    if (type(new) is not dict or set(new)!=set(expected)|{"sha256"}
            or any(type(new[k]) is not type(v) or new[k]!=v for k,v in expected.items())):
        raise ValueError("flat history manifest binding mismatch")
    before,after=old["sha256"],new["sha256"]
    paths=set(p["patch_blobs"])
    if (type(before) is not dict or type(after) is not dict or len(before)!=166
            or set(before)!=set(after) or {k for k in before if before[k]!=after[k]}!=paths):
        raise ValueError("unexpected flat history inventory change")
    for location,inventory,name in ((base,before,oldname),(candidate,after,newname)):
        actual=set()
        for entry in location.rglob("*"):
            if entry.is_symlink():raise ValueError("symlink forbidden")
            if entry.is_file():actual.add(entry.relative_to(location).as_posix())
            elif not entry.is_dir():raise ValueError("unexpected file type")
        if actual!=set(inventory)|{name}:raise ValueError("unlisted flat history file")
        for filename,digest in inventory.items():
            payload=bounded(location/source_path(filename),2*1024*1024,trust)
            if sha(payload)!=hex_value(digest,64):raise ValueError("flat history file mismatch")
            if location==candidate and filename in paths and blob(payload)!=p["patch_blobs"][filename]:
                raise ValueError("flat history blob mismatch")
    return raw,len(before),len(after)


def verify_package(base,candidate,p,*,trust=trusted):
    oldraw=bounded(base/"management-window-manifest.json",65536,trust)
    newraw=bounded(candidate/"review-manifest.json",65536,trust)
    if sha(oldraw)!=p["base_manifest_sha256"] or sha(newraw)!=p["manifest_sha256"]:
        raise ValueError("manifest digest mismatch")
    old,new=decode(oldraw),decode(newraw)
    for k,v in {"state":"unsigned_review_only","symbol":"XAUTUSD","scope":"demo_only","base_release":p["base_release"],"base_manifest_sha256":p["base_manifest_sha256"],"patch_commit":p["commit"],"patch_blobs":p["patch_blobs"],"deployment_authorized":False,"signature_verified":False}.items():
        if type(new.get(k)) is not type(v) or new.get(k)!=v:raise ValueError("review manifest mismatch")
    before,after=old["sha256"],new["sha256"]
    if type(before) is not dict or type(after) is not dict or not 1<=len(before)<=512 or len(after)>512:
        raise ValueError("invalid source inventory")
    if set(after)!=set(before)|PATCH_PATHS:raise ValueError("inventory mismatch")
    for name,h in before.items():
        if sha(bounded(base/source_path(name),2*1024*1024,trust))!=hex_value(h,64):
            raise ValueError("baseline file mismatch")
    for name,h in after.items():
        raw=bounded(candidate/source_path(name),2*1024*1024,trust)
        if sha(raw)!=hex_value(h,64):raise ValueError("candidate file mismatch")
        if name in PATCH_PATHS:
            if blob(raw)!=p["patch_blobs"][name]:raise ValueError("patch blob mismatch")
        elif h!=before[name]:raise ValueError("unexpected source change")
    actual=set()
    for entry in candidate.rglob("*"):
        if entry.is_symlink():raise ValueError("symlink forbidden")
        if entry.is_file():actual.add(entry.relative_to(candidate).as_posix())
        elif not entry.is_dir():raise ValueError("unexpected file type")
    if actual!=set(after)|{"review-manifest.json"}:raise ValueError("unlisted file")
    return newraw,len(before),len(after)

def verify_composite_package(base,candidate,recovery_manifest,p,*,trust=trusted):
    """Bind the original recovery review and exact runtime overlay to one inventory."""
    oldraw=bounded(base/"management-window-manifest.json",65536,trust)
    recoveryraw=bounded(recovery_manifest,65536,trust)
    newraw=bounded(candidate/"composite-review-manifest.json",65536,trust)
    if (sha(oldraw)!=p["base_manifest_sha256"]
        or sha(recoveryraw)!=p["recovery_review_manifest_sha256"]
        or sha(newraw)!=p["manifest_sha256"]):
        raise ValueError("composite manifest digest mismatch")
    old,recovery,new=map(decode,(oldraw,recoveryraw,newraw))
    common={"symbol":"XAUTUSD","scope":"demo_only","base_release":p["base_release"],
            "base_manifest_sha256":p["base_manifest_sha256"],"deployment_authorized":False,
            "signature_verified":False}
    def exact_fields(doc,expected):
        if type(doc) is not dict or set(doc)!=set(expected)|{"sha256"}:
            raise ValueError("manifest fields mismatch")
        if any(type(doc[k]) is not type(v) or doc[k]!=v for k,v in expected.items()):
            raise ValueError("manifest binding mismatch")
    exact_fields(recovery,dict(common,state="unsigned_review_only",patch_commit=p["recovery_commit"],
                               patch_blobs=p["patch_blobs"]))
    exact_fields(new,dict(common,schema_version=1,state="unsigned_composite_review_only",
                          recovery_review_manifest_sha256=p["recovery_review_manifest_sha256"],
                          recovery_commit=p["recovery_commit"],runtime_overlay_commit=p["commit"],
                          recovery_patch_blobs=p["patch_blobs"],runtime_overlay_blobs=p["runtime_overlay_blobs"],
                          independent_review_verified=False,execution_effect="none"))
    before,intermediate,after=old["sha256"],recovery["sha256"],new["sha256"]
    if any(type(x) is not dict or not 1<=len(x)<=512 for x in (before,intermediate,after)):
        raise ValueError("invalid composite inventory")
    if set(intermediate)!=set(before)|PATCH_PATHS or set(after)!=set(intermediate)|OVERLAY_PATHS:
        raise ValueError("composite inventory mismatch")
    for name,h in before.items():
        if sha(bounded(base/source_path(name),2*1024*1024,trust))!=hex_value(h,64):
            raise ValueError("baseline file mismatch")
    for name,h in intermediate.items():
        hex_value(h,64)
        if name not in PATCH_PATHS and h!=before[name]:
            raise ValueError("unexpected recovery source change")
        if name not in OVERLAY_PATHS and h!=after[name]:
            raise ValueError("recovery file not preserved")
    for name,h in after.items():
        raw=bounded(candidate/source_path(name),2*1024*1024,trust)
        if sha(raw)!=hex_value(h,64):raise ValueError("composite file mismatch")
        expected=p["runtime_overlay_blobs"].get(name,p["patch_blobs"].get(name))
        if expected is not None and blob(raw)!=expected:raise ValueError("composite blob mismatch")
    actual=set()
    for entry in candidate.rglob("*"):
        if entry.is_symlink():raise ValueError("symlink forbidden")
        if entry.is_file():actual.add(entry.relative_to(candidate).as_posix())
        elif not entry.is_dir():raise ValueError("unexpected file type")
    if actual!=set(after)|{"composite-review-manifest.json"}:raise ValueError("unlisted composite file")
    return newraw,len(before),len(after)


def signature_verified(raw,signature,key,p):
    if p["public_key_sha256"] is None:return False
    if sha(key)!=p["public_key_sha256"] or len(signature)!=64:return False
    try:
        public=load_pem_public_key(key)
        if not isinstance(public,Ed25519PublicKey):return False
        public.verify(signature,(COMPOSITE_DOMAIN if p.get('version')==2 else DOMAIN)+raw)
        return True
    except (InvalidSignature,ValueError,TypeError):
        return False

def admin_envelope_verified(p,*,policy_path=ADMIN_BINDING_POLICY,trust=trusted):
    """Require exact locally provisioned envelope identity and the existing Admin key.

    A missing policy leaves a review unsigned. Invalid or mismatched configured
    evidence fails closed. This does not treat a signed Admin release as a
    reviewed Gold deployment authorization.
    """
    import vm_release
    import consolidated_package as package
    from gold_package_binding import bound_policy
    try:
        raw=bounded(Path(policy_path),4096,trust)
    except FileNotFoundError:
        return False
    q=decode(raw)
    if (type(q) is not dict or set(q)!={"version","admin_commit","sequence","admin_manifest_sha256"}
            or type(q["version"]) is not int or q["version"]!=1):
        raise ValueError("invalid Admin envelope policy")
    commit=hex_value(q["admin_commit"],40)
    md=hex_value(q["admin_manifest_sha256"],64)
    seq=package._sequence(q["sequence"])
    directory=vm_release.CONSOLIDATED_CANDIDATES/commit
    for name in (*package.ARTIFACTS,package.ENVELOPE,package.SIGNATURE):
        trust(directory/name)
    key=bounded(vm_release.KEYS/"release.pub",8192,trust)
    report,bound=bound_policy(directory,commit,seq,public_key=key)
    if report["manifest_sha256"]!=md or bound!=p:
        raise PermissionError("Admin envelope Gold binding mismatch")
    return report["signature_verified"] is True


def operational_review(raw,signature,key,*,commit,manifest,admin_commit,admin_manifest,base_manifest,now):
    """Separate explicit review statement under the EXISTING Admin release key.

    A valid release envelope alone is deliberately insufficient. The signer
    must independently review the exact Gold/Admin pair and sign this distinct
    domain. This never approves a host operation or grants order authority.
    """
    fields={'version','symbol','environment','gold_commit','gold_manifest_sha256',
        'admin_commit','admin_manifest_sha256','base_manifest_sha256','review_reference',
        'reviewed_at','expires_at','scope','deployment_authorized'}
    doc=decode(raw)
    expected=dict(version=1,symbol='XAUTUSD',environment='demo',
        gold_commit=hex_value(commit,40),gold_manifest_sha256=hex_value(manifest,64),
        admin_commit=hex_value(admin_commit,40),admin_manifest_sha256=hex_value(admin_manifest,64),
        base_manifest_sha256=hex_value(base_manifest,64),scope='gold_demo_operational_review',
        deployment_authorized=False)
    if (type(doc) is not dict or set(doc)!=fields
            or any(type(doc.get(k)) is not type(v) or doc[k]!=v for k,v in expected.items())):
        raise PermissionError('operational review scope mismatch')
    if (type(now) is not int or type(doc['reviewed_at']) is not int or type(doc['expires_at']) is not int
            or not 0<=doc['reviewed_at']<=now<doc['expires_at']<=doc['reviewed_at']+30*86400):
        raise PermissionError('operational review expired or not yet valid')
    ref=doc['review_reference']
    if type(ref) is not str or not re.fullmatch(r'https://github\.com/mkraja826/Tradebot2\.0/pull/[1-9][0-9]*#pullrequestreview-[1-9][0-9]*',ref):
        raise ValueError('exact independent review reference required')
    if type(key) is not bytes or len(key)!=32 or type(signature) is not bytes or len(signature)!=64:
        raise ValueError('existing pinned release key and signature required')
    Ed25519PublicKey.from_public_bytes(key).verify(signature,OPERATIONAL_REVIEW_DOMAIN+raw)
    return dict(independent_review_verified=True,review_sha256=sha(raw),
                review_reference=ref,deployment_authorized=False,execution_effect='none')


class OperationalReview:
    """Protected on-host review reader, configured by the existing provisioner."""
    def __init__(self,commit,manifest,admin_commit,admin_manifest,*,root=STAGING_ROOT,key=None,trust=trusted,clock=time.time):
        import vm_release
        self.commit=hex_value(commit,40);self.manifest=hex_value(manifest,64)
        self.admin_commit=hex_value(admin_commit,40);self.admin_manifest=hex_value(admin_manifest,64)
        self.root=Path(root);self.key=vm_release.KEYS/'release.pub' if key is None else Path(key)
        self.trust=trust;self.clock=clock
    def inspect(self,base_manifest):
        stage=self.root/self.commit
        return operational_review(bounded(stage/'operational-review.json',8192,self.trust),
            bounded(stage/'operational-review.sig',64,self.trust),bounded(self.key,32,self.trust),
            commit=self.commit,manifest=self.manifest,admin_commit=self.admin_commit,
            admin_manifest=self.admin_manifest,base_manifest=base_manifest,now=int(self.clock()))

class Registry:
    def __init__(self,root,policy=POLICY,base_root=BASE_ROOT,staging_root=STAGING_ROOT,*,trust=trusted,directory=protected_directory,admin_binding_policy=ADMIN_BINDING_POLICY):
        self.root=Path(root);self.policy=Path(policy);self.base_root=Path(base_root);self.staging_root=Path(staging_root)
        self.trust=trust;self.directory=directory;self.admin_binding_policy=Path(admin_binding_policy)

    def inspect(self,commit_sha,manifest_sha256):
        commit=hex_value(commit_sha,40);md=hex_value(manifest_sha256,64)
        if commit=="4c98e9b6fbd1cca8db07e85f04a914c5408c1668":
            from gold_v42_registry import inspect_standalone
            return inspect_standalone(self,commit,md)
        p=validate_policy(decode(bounded(self.policy,65536,self.trust)),commit,md)
        base=self.directory(self.base_root/p["base_release"])
        stage=self.directory(self.staging_root/commit)
        candidate=self.directory(stage/"package")
        if p["version"] in (3,4):
            raw,nold,nnew=verify_amendment_package(base,candidate,p,trust=self.trust)
            signature_name="management-amendment-manifest.sig"
        elif p["version"]==2:
            raw,nold,nnew=verify_composite_package(base,candidate,stage/"recovery-review-manifest.json",p,trust=self.trust)
            signature_name="composite-review-manifest.sig"
        else:
            raw,nold,nnew=verify_package(base,candidate,p,trust=self.trust)
            signature_name="review-manifest.sig"
        signed=False
        if p["public_key_sha256"] is not None:
            try:
                signed=signature_verified(raw,bounded(stage/signature_name,64,self.trust),
                    bounded(self.policy.parent/"gold-release-review.pub",8192,self.trust),p)
            except FileNotFoundError:pass
        elif p['version'] in (2,3,4):
            signed=admin_envelope_verified(p,policy_path=self.admin_binding_policy,trust=self.trust)
        registry=self.directory(self.root/"gold-release-registry")
        record=registry/(commit+".json")
        registered=False
        try:
            record_data=decode(bounded(record,4096,self.trust))
            registered=record_data=={"commit":commit,"manifest_sha256":md,"base_manifest_sha256":p["base_manifest_sha256"]}
            if not registered:raise ValueError("registration mismatch")
        except FileNotFoundError:pass
        return {"status":"registered_review" if registered else "verified_unregistered_review",
                "symbol":"XAUTUSD","environment":"demo","commit_sha":commit,"manifest_sha256":md,
                "base_manifest_sha256":p["base_manifest_sha256"],"baseline_files":nold,"candidate_files":nnew,
                "integrity_verified":True,"signature_verified":signed,"registered":registered,
                "independent_review_verified":False,"deployment_authorized":False,"execution_effect":"none"}

    def register(self,commit_sha,manifest_sha256):
        r=self.inspect(commit_sha,manifest_sha256)
        if r["registered"]:return r
        root=self.directory(self.root/"gold-release-registry")
        path=root/(commit_sha+".json")
        data={"commit":commit_sha,"manifest_sha256":manifest_sha256,"base_manifest_sha256":r["base_manifest_sha256"]}
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"w") as f:
            json.dump(data,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        result=self.inspect(commit_sha,manifest_sha256)
        if not result["registered"]:raise RuntimeError("registration postcondition")
        return dict(result,execution_effect="review_candidate_registered")
