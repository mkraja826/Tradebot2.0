"""Deterministic offline RC bundle with explicit inventory; no install authority."""
from pathlib import Path
from hashlib import sha256
import argparse,json,sys,sqlite3,zipfile,stat
from zoneinfo import ZoneInfo
from .release_runtime import VERSION,load_config,storage_plan
from .arbitration import REGISTRY

BASELINE="e6d2b391a0df1c977e6a94d19addf8af28350cce"
ROOT="research/gold_v23/"
MODULES=(
    "__init__","analytics_api","arbitration","backtest_features","contracts","control_api",
    "historical_backtest","integration","loss_recovery","macro_intelligence","market_features",
    "opening_range_breakout","position_api","position_intelligence","profit_retention",
    "release_candidate","release_runtime","review_api","risk_allocation","shadow_trading",
    "strategy_analytics","strategy_control","strategy_memory","structure_breakout",
    "swing_continuation","system_api","system_monitor","trade_review","trend_pullback",
    "volatility_expansion","vwap_mean_reversion","walk_forward")
TESTS=("arbitration","historical_backtest","independent_strategy_matrix","integration",
    "loss_recovery","macro_intelligence","opening_range_breakout","position_intelligence",
    "profit_retention","release_candidate","risk_allocation","shadow_trading","strategy_analytics",
    "strategy_control","strategy_memory","structure_breakout","swing_continuation","system_monitor",
    "trade_review","trend_pullback","volatility_expansion","vwap_mean_reversion","walk_forward")
ASSETS=tuple(folder+"_ui/"+name+"."+ext for folder,name in (
    ("analytics","analytics"),("control","strategy-controls"),("position","positions"),
    ("review","reviews"),("system","system")) for ext in ("html","css","js"))
DOCS=("M24_TEST_REPORT.md","M25_BACKTEST_REPORT.md","M25_BACKTEST_SUMMARY.json",
    "M26_WALK_FORWARD_REPORT.md","M26_WALK_FORWARD_SUMMARY.json","M27_SHADOW_REPORT.md",
    "M27_SHADOW_SUMMARY.json","M28_INTEGRATION_REPORT.md","M28_INTEGRATION_SUMMARY.json",
    "RELEASE_RUNBOOK.md","release_config.example.json")
PATHS=tuple(sorted(ROOT+x for x in (*(n+".py" for n in MODULES),
    *("tests/test_"+n+".py" for n in TESTS),*ASSETS,*DOCS)))
MANIFEST=ROOT+"RELEASE_MANIFEST.json"
MAX_FILE=128*1024
MAX_BUNDLE=4*1024*1024

def digest(raw):return sha256(raw).hexdigest()
def canonical(x):return (json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

def dependencies():
    # Explicitly tested support; future Python versions need their own acceptance.
    if sys.version_info[:2] not in ((3,11),(3,12),(3,13)):raise ValueError("unsupported_python")
    if sqlite3.sqlite_version_info<(3,24,0):raise ValueError("sqlite_version_unsupported")
    for zone in ("Asia/Tokyo","Europe/London","America/New_York","Asia/Kolkata"):ZoneInfo(zone)
    return dict(python=".".join(map(str,sys.version_info[:3])),sqlite=sqlite3.sqlite_version,
        timezone_data="available",external_python_packages=[],execution_effect="none")

def payload(root):
    base=Path(root).absolute();out={}
    if any(p.is_symlink() for p in (base,*base.parents)):raise ValueError("symlink_release_root")
    for name in PATHS:
        p=base/name
        if any(x.is_symlink() for x in (p,*p.parents)) or not p.is_file() or p.stat().st_size>MAX_FILE:
            raise ValueError("invalid_release_file:"+name)
        out[name]=p.read_bytes()
    return out

def manifest_for(files):
    if tuple(sorted(files))!=PATHS:raise ValueError("inventory_mismatch")
    return dict(release=VERSION,baseline_revision=BASELINE,environment="delta_india_demo",
        symbol="XAUTUSD",order_submission=False,activation=False,
        dependencies=dict(python="3.11-3.13 (3.13 tested on VM)",sqlite_min="3.24.0",
            iana_timezones=["Asia/Tokyo","Europe/London","America/New_York","Asia/Kolkata"],
            external_python_packages=[],browser="existing authenticated dashboard; no JS build step"),
        strategies=[dict(family=f,version=v) for f,v,_,_ in REGISTRY],
        files=[dict(path=n,bytes=len(files[n]),sha256=digest(files[n])) for n in PATHS])

def build(root,output):
    dependencies()
    load_config(Path(root)/ROOT/"release_config.example.json")
    files=payload(root);m=canonical(manifest_for(files));all_files=dict(files);all_files[MANIFEST]=m
    p=Path(output).absolute()
    if any(x.is_symlink() for x in (p,*p.parents)):raise ValueError("invalid_output_path")
    with zipfile.ZipFile(p,"x",compression=zipfile.ZIP_STORED) as z:
        for name,raw in sorted(all_files.items()):
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0))
            info.create_system=3;info.external_attr=0o100644<<16;info.compress_type=zipfile.ZIP_STORED
            z.writestr(info,raw)
    if p.stat().st_size>MAX_BUNDLE:raise ValueError("bundle_size_limit")
    return dict(bundle_sha256=digest(p.read_bytes()),manifest_sha256=digest(m),
        files=len(files),bundle_bytes=p.stat().st_size,manifest_bytes=len(m),execution_effect="none")

def verify(bundle,*,expected_sha256):
    p=Path(bundle)
    if not p.is_file() or any(x.is_symlink() for x in (p,*p.parents)) or p.stat().st_size>MAX_BUNDLE:
        raise ValueError("invalid_bundle")
    if not isinstance(expected_sha256,str) or len(expected_sha256)!=64 or digest(p.read_bytes())!=expected_sha256:
        raise ValueError("bundle_digest_mismatch")
    with zipfile.ZipFile(p) as z:
        infos=z.infolist();names=[x.filename for x in infos]
        if sorted(names)!=sorted((*PATHS,MANIFEST)):raise ValueError("bundle_inventory_mismatch")
        if any(x.file_size>MAX_FILE or x.compress_type!=zipfile.ZIP_STORED or not stat.S_ISREG(x.external_attr>>16) or x.flag_bits&1 for x in infos):
            raise ValueError("invalid_bundle_member")
        raw={n:z.read(n) for n in PATHS}
        expected=canonical(manifest_for(raw))
        if z.read(MANIFEST)!=expected:raise ValueError("manifest_mismatch")
    return dict(status="verified",files=len(raw),bundle_sha256=expected_sha256,
        manifest_sha256=digest(expected),bytes=p.stat().st_size,signature_verified=False,execution_effect="none")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    b=sub.add_parser("build");b.add_argument("--root",required=True);b.add_argument("--output",required=True)
    v=sub.add_parser("verify");v.add_argument("--bundle",required=True);v.add_argument("--sha256",required=True)
    sub.add_parser("dependencies")
    s=sub.add_parser("storage");s.add_argument("--path",required=True)
    a=p.parse_args()
    result=build(a.root,a.output) if a.action=="build" else verify(a.bundle,expected_sha256=a.sha256) if a.action=="verify" else dependencies() if a.action=="dependencies" else storage_plan(a.path)
    print(json.dumps(result,indent=2,allow_nan=False))

if __name__=="__main__":main()
