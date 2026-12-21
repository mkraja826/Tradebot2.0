"""V2.3 production composition for the existing signed demo release selector.

No installer, signer, key creation, service control or automatic activation.
Configuration is a public operating-policy document bound by the release
manifest; credentials come only from the existing Gold runtime configuration.
Preflight performs read-only exchange observations without changing journals.
"""
import argparse,hashlib,json,os,re,signal,stat,threading,tempfile
from pathlib import Path,PurePosixPath
from dataclasses import fields
from decimal import Decimal
from .historical_backtest import Config
from .release_runtime import parse
from .execution_contract import Scope
from .demo_execution import Journal
from .strategy_control import Registry
from .live_market import LiveMarket
from .live_tape import Tape
from .broker_observation import Collector
from .legacy_demo_transport import LegacyDemoTransport

VERSION="gold-v23-operational.1"
DATA_ROOT=Path("/var/lib/recover-trading/gold-v23-execution")
CONFIG_PATH=Path("/etc/recover-trading/gold-v23-runtime.json")
STATUS_PATH=Path("/var/lib/recover-trading/gold-v2-mark-execution/mark_execution_status.json")
MACRO_PATH=STATUS_PATH.with_name("v23-public-macro.json")
MANIFEST_NAME="gold-v23-runtime-manifest.json"
BASE_COMMIT="f06fcbc5920dce1a34ddff94bbccb153be89ec6b"
BASE_MANIFEST="46662372c062b7142c5a708231a415c69e4b9bfa726191a2480029d45bf1ecd7"
CONFIG_FIELDS={"version","environment","symbol","account_id","product_id","model"}


def digest(raw):return hashlib.sha256(raw).hexdigest()

def config_value(data):
    if (type(data) is not dict or set(data)!=CONFIG_FIELDS or data["version"]!=VERSION
        or data["environment"]!="delta_india_demo" or data["symbol"]!="XAUTUSD"
        or not isinstance(data["model"],dict) or set(data["model"])!={f.name for f in fields(Config)}):
        raise ValueError("invalid_operational_configuration")
    s=Scope(data["account_id"],data["product_id"])
    if not s.valid():raise ValueError("demo_account_product_required")
    c=Config(**data["model"]);c.validate()
    if c.leverage!=20 or not 720<=c.history_bars<=2000:
        raise ValueError("existing_leverage_and_native_history_required")
    return s,c

def protected_file(path,max_bytes):
    from recover_trading.gold_runtime_gate import protected_root
    p=Path(path).absolute();protected_root(p.parent)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode&0o022 or info.st_nlink!=1 or info.st_size>max_bytes:
            raise PermissionError("protected_release_file_required")
        with os.fdopen(fd,"rb") as f:fd=None;raw=f.read(max_bytes+1)
        if len(raw)>max_bytes:raise ValueError("oversize_release_file")
        return raw
    finally:
        if fd is not None:os.close(fd)

def verify_runtime(root,config_raw,*,commit,manifest_sha256):
    root=Path(root).absolute()
    if not re.fullmatch("[0-9a-f]{40}",commit) or not re.fullmatch("[0-9a-f]{64}",manifest_sha256):raise ValueError("exact_release_identity_required")
    raw=protected_file(root/MANIFEST_NAME,262144)
    if digest(raw)!=manifest_sha256:raise ValueError("runtime_manifest_mismatch")
    m=parse(raw,262144)
    expected={"schema_version","state","source_commit","base_source_commit","base_manifest_sha256","environment","symbol","entrypoint","configuration_sha256","dependencies","sha256"}
    if (not isinstance(m,dict) or set(m)!=expected or m["schema_version"]!=1
        or type(m["schema_version"]) is not int or m["state"]!="unsigned_operational_review_only" or m["source_commit"]!=commit
        or m["base_source_commit"]!=BASE_COMMIT or m["base_manifest_sha256"]!=BASE_MANIFEST
        or m["environment"]!="demo" or m["symbol"]!="XAUTUSD" or m["entrypoint"]!="research.gold_v23.operational_entry"
        or m["configuration_sha256"]!=digest(config_raw) or not isinstance(m["sha256"],dict) or not 1<=len(m["sha256"])<=512):
        raise ValueError("runtime_binding_mismatch")
    inventory=m["sha256"]
    required={"research/gold_v23/operational_entry.py","research/gold_v23/operational_runtime.py",
        "research/gold_v23/demo_execution.py","recover_trading/broker.py","recover_trading/gold_runtime_gate.py"}
    if not required<=set(inventory):raise ValueError("incomplete_operational_inventory")
    for name,h in inventory.items():
        if not isinstance(name,str) or any(c in name for c in ("\\",":","\x00")):raise ValueError("invalid_inventory_path")
        path=PurePosixPath(name)
        if (str(path)!=name or path.is_absolute() or any(x in (".","..") for x in path.parts)
            or not re.fullmatch("[0-9a-f]{64}",h)):raise ValueError("invalid_inventory_path")
        if digest(protected_file(root.joinpath(*path.parts),2*1024*1024))!=h:raise ValueError("loaded_source_mismatch")
    # Bind the code actually imported into this process, not just an inventory
    # in a similarly named directory. Later imports resolve from this same root.
    import sys
    for name,module in tuple(sys.modules.items()):
        if name.startswith(("research.gold_v23","research.gold_v22","recover_trading","tradebot")) and getattr(module,"__file__",None):
            loaded=Path(module.__file__).resolve()
            if root not in loaded.parents or loaded.relative_to(root).as_posix() not in inventory:
                raise ValueError("imported_module_outside_release")
    from .release_candidate import dependencies
    import importlib.metadata
    dependencies()
    if m["dependencies"]!={"python":"3.11-3.13","sqlite_min":"3.24.0","websockets":"15.0.1"} or importlib.metadata.version("websockets")!="15.0.1":
        raise ValueError("reviewed_runtime_dependencies_required")
    return dict(source_commit=commit,manifest_sha256=manifest_sha256,loaded_source_verified=True,files=len(inventory))

def existing_namespace(root,scope):
    root=Path(root).absolute()
    if root!=DATA_ROOT:raise ValueError("fixed_v23_namespace_required")
    if root.is_symlink() or not root.is_dir():raise ValueError("provisioned_v23_namespace_required")
    for name in ("v23-execution-operational.sqlite","settings.sqlite","v23-tape-operational.sqlite"):
        p=root/name;info=p.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid() or info.st_mode&0o077 or p.is_symlink()):
            raise PermissionError("private_provisioned_v23_database_required")
    journal=Journal(root/"v23-execution-operational.sqlite",scope)
    registry=Registry(root/"settings.sqlite",account=scope.account_id,environment=scope.environment,symbol=scope.symbol)
    registry.snapshot()
    return journal,registry,Tape(root/"v23-tape-operational.sqlite",scope)


def preflight(journal,market,collector,identity):
    """Observe only: never reconcile/mutate journals or stage a request."""
    from .operational_preview import owned_seed
    seed,pending=owned_seed(journal)
    observed=collector.collect(seed=seed,leverage=market.leverage(),pending_reduction=pending)
    return dict(version=VERSION,identity=identity,broker_snapshot_verified=observed.snapshot is not None,
        position_flat=observed.snapshot.flat() if observed.snapshot else None,warnings=list(observed.warnings),execution_effect="none")


def publish_status(event):
    """Existing monitoring file only. Never rewrite historical trading records."""
    report=dict(version=VERSION,symbol="XAUTUSD",mode="demo_mark_execution",
        timestamp=event["observed_at"],execution_enabled=event["execution_enabled"],
        controller=dict(status=event["status"]),errors={},warnings=event["warnings"],
        release_identity=event.get("release_identity"),execution_effect=event["execution_effect"])
    raw=json.dumps(report,allow_nan=False,separators=(",",":")).encode()
    fd,name=tempfile.mkstemp(prefix=".gold-v23-status-",dir=STATUS_PATH.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(name,STATUS_PATH)
    finally:
        if os.path.exists(name):os.unlink(name)
    print(json.dumps(event,allow_nan=False,separators=(",",":")),flush=True)

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight",action="store_true");mode.add_argument("--execute-demo",action="store_true")
    p.add_argument("--entry-gate-commit",required=True);p.add_argument("--entry-gate-manifest",required=True)
    p.add_argument("--config",default=str(CONFIG_PATH));p.add_argument("--interval",type=float,default=15)
    args=p.parse_args(argv)
    if args.config!=str(CONFIG_PATH):p.error("existing protected deployment configuration required")
    if not 10<=args.interval<=60:p.error("existing 10-60 second loop interval required")
    try:
        raw=protected_file(CONFIG_PATH,65536);scope,model=config_value(parse(raw,65536))
        root=Path(__file__).resolve().parents[2]
        identity=verify_runtime(root,raw,commit=args.entry_gate_commit,manifest_sha256=args.entry_gate_manifest)
        from recover_trading.gold_v2_runtime import config
        from recover_trading.broker import DeltaDemo
        from recover_trading.gold_runtime_gate import EntryGate
        gold,btc,main_id,key,secret,allocation=config(os.environ)
        if scope.account_id!=gold or Decimal(str(model.margin_fraction))!=allocation:
            raise ValueError("existing_gold_account_and_allocation_required")
        broker=DeltaDemo(key,secret)
        journal,registry,tape=existing_namespace(DATA_ROOT,scope)
        market=LiveMarket(broker,scope,tape=tape);collector=Collector(broker,scope)
        if args.preflight:
            report=preflight(journal,market,collector,identity)
            print(json.dumps(report),flush=True)
            return 0 if report["broker_snapshot_verified"] else 1
        gate=EntryGate(args.entry_gate_commit,args.entry_gate_manifest)
        from .operational_runtime import Runtime
        from recover_trading.gold_v2_entry_hours import entry_pause_reason
        from .live_context import Context,PublishedContext
        published=PublishedContext(MACRO_PATH)
        runtime=Runtime(journal,collector,market,registry,model,context=Context(market,macro_source=published),transport=LegacyDemoTransport(broker,scope),gate=gate,enabled=True,entry_calendar=entry_pause_reason,recovery_factory=lambda:DeltaDemo(key,secret))
        runtime.release_identity=identity
        stop=threading.Event()
        for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.set())
        try:
            threading.Thread(target=published.run,args=(stop,),daemon=True,name="gold-public-macro").start()
        except RuntimeError:published.failed=("worker_start",)
        try:
            from .decision_evidence import Observer
            from .evidence_retention import configured
            observer=Observer(configured(os.environ),scope=scope)
            observer.start()
            runtime.evidence=observer
        except Exception:
            runtime.evidence_failed=True
        try:runtime.run(stop,interval=args.interval,observe=publish_status)
        finally:
            stop.set()
            if getattr(runtime,"evidence",None) is not None:
                try:print(json.dumps(runtime.evidence.shutdown()),flush=True)
                except Exception:runtime.evidence.stop.set()
        return 0
    except Exception as exc:
        print(json.dumps(dict(version=VERSION,status="runtime_not_started_or_stopped",error_type=type(exc).__name__,execution_effect="unverified" if args.execute_demo else "none")),flush=True)
        return 1

if __name__=="__main__":raise SystemExit(main())
