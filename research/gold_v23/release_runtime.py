"""M29 observation-only runtime boundary. No broker, credential or service API."""
from dataclasses import fields
from pathlib import Path
from contextlib import closing
import json,sqlite3,shutil,time
from .historical_backtest import Config,Bar,STEP,valid_bar,load_archive
from .vwap_mean_reversion import TradePrint
from .macro_intelligence import MacroSnapshot,Point,Move,Event
from .integration import Integrated,LANES
from .strategy_control import MODES
from .arbitration import FAMILIES
from .strategy_memory import scope

VERSION="gold-v23-rc.1"
MAX_OBSERVATION_BYTES=2*1024*1024
MAX_PRINTS=20000
MAX_EVENTS=256
MAX_ARCHIVE_BARS=2880
CONFIG_KEYS={"release","account_id","source","mode","model","initial_modes","order_submission"}
DATABASES=("settings.sqlite","shadow-independent.sqlite","shadow-shared.sqlite",
           "learning-independent.sqlite","learning-shared.sqlite")

def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise ValueError("duplicate_json_key")
        result[key]=value
    return result

def parse(raw,limit=MAX_OBSERVATION_BYTES):
    if not isinstance(raw,(str,bytes)) or len(raw)>limit:raise ValueError("invalid_json_size")
    def invalid(_):raise ValueError("nonfinite_json")
    return json.loads(raw,object_pairs_hook=unique,parse_constant=invalid)

def exact(data,keys,required=None):
    if not isinstance(data,dict) or set(data)-set(keys) or not set(keys if required is None else required)<=set(data):
        raise ValueError("unexpected_or_missing_fields")

def config_value(data):
    exact(data,CONFIG_KEYS)
    if data["release"]!=VERSION or data["order_submission"] is not False or data["mode"] not in ("archive","forward_observation"):
        raise ValueError("invalid_release_scope")
    m=data["model"];exact(m,{f.name for f in fields(Config)})
    c=Config(**m);c.validate()
    if c.history_bars<720:raise ValueError("insufficient_native_feature_history")
    scope(data["account_id"],c.environment,c.symbol)
    if not isinstance(data["source"],str) or not data["source"].strip() or len(data["source"])>128:raise ValueError("invalid_source")
    modes=data["initial_modes"];exact(modes,FAMILIES)
    if any(v not in MODES for v in modes.values()):raise ValueError("invalid_strategy_modes")
    return c

def load_config(path):
    p=Path(path)
    if not p.is_file() or any(x.is_symlink() for x in (p,*p.parents)) or p.stat().st_size>65536:
        raise ValueError("invalid_config_file")
    data=parse(p.read_bytes(),65536);config_value(data);return data

def make_runtime(root,data,**kwargs):
    c=config_value(data)
    return Integrated(root,account_id=data["account_id"],config=c,source=data["source"],
        mode=data["mode"],initial_modes=data["initial_modes"],**kwargs)

def macro_from(data,boundary):
    if data is None:return None
    exact(data,{"as_of","dxy","us2y","us10y","events"},{"as_of"})
    if type(data["as_of"]) is not int or data["as_of"]!=boundary:raise ValueError("macro_boundary_mismatch")
    def move(d):
        if d is None:return None
        exact(d,{"prior","current","source"})
        def point(x):
            exact(x,{"value","observed_at","available_at"})
            return Point(**x)
        return Move(point(d["prior"]),point(d["current"]),d["source"])
    events=data.get("events")
    if events is not None:
        if not isinstance(events,list) or len(events)>MAX_EVENTS:raise ValueError("invalid_event_list")
        events=tuple(Event(**x) for x in events)
    return MacroSnapshot(boundary,*(move(data.get(k)) for k in ("dxy","us2y","us10y")),events)

def observation(data,*,source,now):
    exact(data,{"environment","symbol","source","observed_at","bar","macro"},
          {"environment","symbol","source","observed_at","bar"})
    if (data["environment"],data["symbol"],data["source"])!=("delta_india_demo","XAUTUSD",source):
        raise ValueError("observation_scope_mismatch")
    raw=data["bar"]
    exact(raw,{"start","open","high","low","close","volume","prints"},
          {"start","open","high","low","close","volume"})
    x=dict(raw);prints=x.pop("prints",None)
    if prints is not None:
        if not isinstance(prints,list) or len(prints)>MAX_PRINTS:raise ValueError("invalid_print_list")
        for t in prints:exact(t,{"timestamp","price","units"})
        prints=tuple(TradePrint(**t) for t in prints)
    b=Bar(**x,prints=prints);at=data["observed_at"]
    if not valid_bar(b) or type(at) is not int or type(now) is not int or not b.end<=at<=now:
        raise ValueError("invalid_observation_time_or_bar")
    warnings=[]
    try:macro=macro_from(data.get("macro"),b.end)
    except (ValueError,TypeError,ArithmeticError,AttributeError):
        macro=None;warnings.append(dict(code="invalid_macro_evidence",severity="warning"))
    return b,at,macro,warnings

class ForwardInput:
    """Caller-supplied observation envelope. No network subscription or provenance claim."""
    def __init__(self,runtime,*,clock=time.time):
        if runtime.mode!="forward_observation":raise ValueError("forward_mode_required")
        self.runtime=runtime;self.clock=clock
    def ingest(self,raw):
        try:b,at,macro,warnings=observation(parse(raw),source=self.runtime.source,now=int(self.clock()))
        except (ValueError,TypeError,OverflowError,KeyError,AttributeError,RecursionError):
            return dict(status="not_processed",warnings=[dict(code="invalid_observation",severity="warning")],execution_effect="none")
        result=self.runtime.ingest(b,observed_at=at,macro=macro)
        result["warnings"][:0]=warnings
        accepted=sum(x["status"] in ("processed","duplicate") for x in result["lanes"].values())
        result.update(status="observed" if accepted==len(LANES) else "partial" if accepted else "not_processed",provenance_verified=False)
        return result

def archive_batch(runtime,path,*,start,end,as_of):
    if runtime.mode!="archive":raise ValueError("archive_mode_required")
    if type(start) is not int or type(end) is not int or end-start>STEP*MAX_ARCHIVE_BARS:
        raise ValueError("archive_batch_limit")
    bars=load_archive(path,start=start,end=end,as_of=as_of)
    count=0;warnings=[]
    for b in bars:
        r=runtime.ingest(b,observed_at=b.end)
        warnings.extend(r["warnings"])
        if not all(x["status"] in ("processed","duplicate") for x in r["lanes"].values()):
            return dict(status="partial",processed=count,next_start=b.start,warnings=warnings,execution_effect="none")
        count+=1
    return dict(status="completed",processed=count,next_start=end,warnings=warnings,execution_effect="none")

def storage_plan(path,*,trades_per_day=100,days=90,bytes_per_trade=16384,backup_copies=2,
                 reserve_bytes=2*1024**3,bundle_bytes=2*1024**2):
    """Advisory budget, not a growth guarantee or a gate."""
    vals=(trades_per_day,days,bytes_per_trade,backup_copies,reserve_bytes,bundle_bytes)
    if any(type(x) is not int or x<0 for x in vals) or min(days,bytes_per_trade)<=0:raise ValueError("invalid_storage_assumptions")
    # 2 lanes; reserve 8 MiB for initial databases, indexes and rolling state.
    active=8*1024**2+2*trades_per_day*days*bytes_per_trade+bundle_bytes
    required=active*(1+backup_copies)+reserve_bytes
    disk=shutil.disk_usage(path)
    warnings=[]
    if disk.free<required:warnings.append(dict(code="storage_budget_low",severity="warning"))
    if disk.used/disk.total>=.8:warnings.append(dict(code="disk_utilization_high",severity="warning"))
    return dict(active_estimate_bytes=active,required_free_bytes=required,available_free_bytes=disk.free,
        total_bytes=disk.total,used_bytes=disk.used,assumptions=dict(trades_per_day_per_lane=trades_per_day,
            days=days,bytes_per_trade=bytes_per_trade,backup_copies=backup_copies,reserve_bytes=reserve_bytes,bundle_bytes=bundle_bytes),
        warnings=warnings,execution_effect="none",growth_guaranteed=False)

def restore_rehearsal(source,target,data,*,quiescent=False,adapter_factory=None):
    """Copy only an isolated V2.3 namespace via SQLite backup; never migrate V2.2.

    Caller must ensure source has no writers. No locking/service management,
    no overwrite, delete, rename or activation. A failed copy remains isolated.
    """
    c=config_value(data)
    src=Path(source).absolute();dst=Path(target).absolute()
    if quiescent is not True or src==dst or src in dst.parents or dst in src.parents:
        raise ValueError("quiescent_disjoint_namespace_required")
    for p in (src,dst):
        if not p.name.startswith("v23-integration-") or any(x.is_symlink() for x in (p,*p.parents)):
            raise ValueError("dedicated_namespace_required")
    if not src.is_dir() or dst.exists():raise ValueError("invalid_rehearsal_paths")
    # Validate source identity read-only before creating any destination.
    from . import shadow_trading as sh,strategy_memory as sm,strategy_control as sc
    kwargs={} if adapter_factory is None else {"adapter_factory":adapter_factory}
    from .integration import Coordinator
    registry=sc.Registry(src/"settings.sqlite",account=data["account_id"],environment=c.environment,symbol=c.symbol)
    policy=registry.snapshot()
    for lane in LANES:
        path=src/("shadow-"+lane+".sqlite")
        ledger=src/("learning-"+lane+".sqlite")
        for p in (path,ledger):
            if not p.is_file() or p.is_symlink():raise ValueError("missing_or_foreign_rehearsal_file")
        coord=Coordinator(registry,lane)
        expected=sh.dumps(dict(base=sh.dumps(dict(account=data["account_id"],config={f.name:getattr(c,f.name) for f in fields(c)},
                source=data["source"],mode=data["mode"],version=sh.VERSION)),lane=coord.lane,policy_identity=coord.identity))
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA application_id").fetchone()[0]!=sh.APP_ID or db.execute("PRAGMA user_version").fetchone()[0]!=sh.SCHEMA:
                raise ValueError("foreign_shadow_schema")
            row=db.execute("SELECT identity FROM snapshot WHERE id=1").fetchone()
            if row!=(expected,):raise ValueError("shadow_scope_mismatch")
        with closing(sqlite3.connect(ledger.as_uri()+"?mode=ro",uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            if db.execute("PRAGMA application_id").fetchone()[0]!=sm.APP_ID or db.execute("PRAGMA user_version").fetchone()[0]!=sm.SCHEMA or db.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()!=(data["account_id"],c.environment,c.symbol):
                raise ValueError("foreign_learning_schema_or_scope")
    dst.mkdir(mode=0o700)
    for name in DATABASES:
        a=src/name;b=dst/name
        with closing(sqlite3.connect(a.as_uri()+"?mode=ro",uri=True)) as inp,closing(sqlite3.connect(b)) as out:
            inp.execute("PRAGMA query_only=ON")
            inp.backup(out)
            if out.execute("PRAGMA quick_check").fetchone()!=("ok",):raise ValueError("rehearsal_integrity_failed")
        b.chmod(0o600)
    restored=make_runtime(dst,data,**kwargs)
    if restored.registry.snapshot()!=policy:raise ValueError("policy_copy_mismatch")
    return restored
