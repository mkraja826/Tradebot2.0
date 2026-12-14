"""M30 isolated readiness supplement to immutable RC.1; never activates trading."""
from contextlib import closing
from dataclasses import dataclass,asdict
from pathlib import Path
from hashlib import sha256
import json,sqlite3,time
from . import release_candidate as rc,release_runtime as rr
from .historical_backtest import STEP,Bar,valid_bar
from .arbitration import FAMILIES

VERSION="gold-v23-m30-readiness.1"
RC_COMMIT="e064f038205542eed521ff49ce79fd0ec46a2aa2"
RC_SHA="1f20fa5459c627ea1f5cba3d1b885e2a7d9b9d914f06816e43f2a8994b1e3ed5"
RC_MANIFEST_SHA="ff732cf38e352039e9e66c7edb8d8e79175056e613a3c4a8dfe088f779da2466"
ADDON=("research/gold_v23/operational_readiness.py","research/gold_v23/tests/test_operational_readiness.py","research/gold_v23/M30_READINESS_RUNBOOK.md")
MAX_BARS=2880

def warn(code,**kw):return dict(code=code,severity="warning",**kw)
def isint(x):return type(x) is int
def identifier(x):return isinstance(x,str) and 0<len(x)<=128 and x==x.strip()
def ro(path):
    p=Path(path).absolute()
    if not p.is_file() or any(q.is_symlink() for q in (p,*p.parents)):
        raise ValueError("read_only_regular_path_required")
    db=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=3)
    try:db.execute("PRAGMA query_only=ON")
    except BaseException:db.close();raise
    return db

def read_completed(path,*,start,now,max_bars=MAX_BARS,environment,symbol,source):
    """Read current archive snapshot; observed now != original availability.
    Never fill gaps, assert completeness of tape or subscribe to a feed.
    On gaps return only contiguous prefix and exact retry cursor.
    """
    if (environment,symbol)!=("delta_india_demo","XAUTUSD") or not identifier(source):
        raise ValueError("demo_feed_scope_required")
    if not all(isint(x) for x in (start,now,max_bars)) or start<=0 or start%STEP or now<start or not 1<=max_bars<=MAX_BARS:
        raise ValueError("invalid_feed_cursor")
    boundary=now//STEP*STEP;end=min(boundary,start+max_bars*STEP)
    warnings=[];out=[];cursor=start;latest=None
    try:
        with closing(ro(path)) as db:
            db.execute("BEGIN")
            latest=db.execute("SELECT max(stamp) FROM samples WHERE symbol=? AND series=? AND stamp<?",
                (symbol,"candle:5m",boundary)).fetchone()[0]
            for stamp,raw,count in db.execute("SELECT stamp,min(payload),count(*) FROM samples WHERE symbol=? AND series=? AND stamp>=? AND stamp<? GROUP BY stamp ORDER BY stamp",
                (symbol,"candle:5m",start,end)):
                if stamp!=cursor or count!=1:
                    warnings.append(warn("missing_or_duplicate_interval",retry_start=cursor));break
                try:
                    x=rr.parse(raw,65536)
                    if x["time"]!=stamp:raise ValueError("timestamp_mismatch")
                    bar=Bar(stamp,*(x[k] for k in ("open","high","low","close","volume")))
                    if not valid_bar(bar):raise ValueError("invalid_bar")
                except (ValueError,KeyError,TypeError,ArithmeticError):
                    warnings.append(warn("malformed_archive_row",retry_start=cursor));break
                out.append(dict(environment=environment,symbol=symbol,source=source,observed_at=now,bar=asdict(bar)))
                cursor+=STEP
    except (OSError,sqlite3.Error,ValueError):
        warnings.append(warn("archive_read_unavailable"));out=[];cursor=start
    if cursor<end and not any(w["code"] in ("missing_or_duplicate_interval","malformed_archive_row","archive_read_unavailable") for w in warnings):
        warnings.append(warn("completed_interval_unavailable",retry_start=cursor))
    age=now-(latest+STEP) if isint(latest) and latest%STEP==0 else None
    if age is None or age>600:warnings.append(warn("archive_freshness_unconfirmed"))
    return dict(status="partial" if cursor<end else "observed",observations=out,next_start=cursor,
        latest_completed_start=latest,latest_age_seconds=age,warnings=warnings,
        origin_availability_verified=False,trade_tape_verified=False,broker_verified=False,execution_effect="none")

def journal_ownership(episodes,orders):
    """Read account equality and local attribution counts, never expose IDs.
    Two independently read DBs are NOT an atomic broker snapshot.
    """
    result=dict(status="unavailable",owner_records_match=None,episodes=None,latest_status_counts={},
        warnings=[],broker_verified=False,position_verified=False,execution_effect="none")
    try:
        with closing(ro(episodes)) as e,closing(ro(orders)) as o:
            e.execute("BEGIN");o.execute("BEGIN")
            a=e.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchone()
            b=o.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchone()
            match=bool(a and a[0] is not None and str(a[0]).strip() and a==b)
            count=e.execute("SELECT count(*) FROM gold_v2_episodes").fetchone()[0]
            # Latest stored observation by insertion order, not current broker state.
            rows=e.execute("SELECT json_extract(result,'$.status'),count(*) FROM gold_v2_episode_observations WHERE rowid IN (SELECT max(rowid) FROM gold_v2_episode_observations GROUP BY client_id) GROUP BY 1").fetchall()
            known={"closed","flat_attribution_unverified","holding","open","active"}
            statuses={}
            for k,n in rows:
                k=k if k in known else "other_or_unknown"
                statuses[k]=statuses.get(k,0)+n
            result.update(status="local_observed",owner_records_match=match,episodes=count,latest_status_counts=statuses)
            if not match:result["warnings"].append(warn("journal_account_mismatch"))
            if statuses.get("flat_attribution_unverified"):result["warnings"].append(warn("unverified_flat_attribution",count=statuses["flat_attribution_unverified"]))
            if sum(statuses.values())!=count:result["warnings"].append(warn("episode_observation_count_discrepancy"))
    except (OSError,sqlite3.Error,ValueError):
        result["warnings"].append(warn("local_journal_unavailable"))
    result["warnings"].append(warn("independent_broker_evidence_required"))
    return result

@dataclass(frozen=True)
class PositionEvidence:
    account_id:str
    environment:str
    symbol:str
    observed_at:int
    side:int
    contracts:int
    entry_id:str|None
    family:str|None=None
    version:str|None=None

def compare_ownership(local,broker,*,account_id,now,max_age=90):
    """Compare supplied normalized evidence only. No authentication of sources.
    Flat requires explicit zero on both sides; matching IDs are not attribution proof.
    """
    def valid(x):
        return (isinstance(x,PositionEvidence) and x.account_id==account_id and
            (x.environment,x.symbol)==("delta_india_demo","XAUTUSD") and isint(x.observed_at) and
            0<=now-x.observed_at<=max_age and isint(x.side) and isint(x.contracts) and x.contracts>=0 and
            ((x.contracts==0 and x.side==0 and x.entry_id is None and x.family is None and x.version is None)
            or (x.contracts>0 and x.side in (-1,1) and identifier(x.entry_id))))
    if not identifier(account_id) or not isint(now) or not isint(max_age) or max_age<=0:raise ValueError("invalid_comparison_scope")
    issues=[]
    if not valid(local) or not valid(broker):issues.append(warn("missing_stale_or_wrong_scope_evidence"))
    elif (local.side,local.contracts,local.entry_id)!=(broker.side,broker.contracts,broker.entry_id):
        issues.append(warn("position_identity_discrepancy"))
    elif local.contracts and (local.family not in FAMILIES or not identifier(local.version)):
        issues.append(warn("strategy_owner_unverified"))
    elif local.contracts and ((broker.family is not None and broker.family!=local.family) or (broker.version is not None and broker.version!=local.version)):
        issues.append(warn("strategy_owner_discrepancy"))
    return dict(status="matching_supplied_evidence" if not issues else "unconfirmed",warnings=issues,
        independently_verified=False,authorizes_execution=False,execution_effect="none")

def auth_contract(existing_api):
    """Require the original owner+PIN+maintenance boundary, no fallback."""
    ok=all(callable(x) for x in (getattr(existing_api,"authorize",None),
        getattr(existing_api,"session_authorized",None),getattr(getattr(existing_api,"maintenance",None),"authorize",None)))
    return dict(status="compatible" if ok else "unconfirmed",warnings=[] if ok else [warn("pin_aware_boundary_required")],
        actual_session_verified=False,execution_effect="none")

def mount_rehearsal(runtime,base,existing_api,*,lane="shared",clock=time.time):
    if auth_contract(existing_api)["status"]!="compatible":raise ValueError("pin_aware_boundary_required")
    return runtime.mount(base,existing_api,lane=lane,allowed_hosts=("tradingbot.micirql.com",),clock=clock)

def signing_statement(root,bundle):
    """Prepare exact review statement, no key access/signing or registration."""
    v=rc.verify(bundle,expected_sha256=RC_SHA)
    if v["manifest_sha256"]!=RC_MANIFEST_SHA:raise ValueError("rc_manifest_mismatch")
    base=Path(root).absolute();entries=[]
    for rel in ADDON:
        p=base/rel
        if not p.is_file() or any(x.is_symlink() for x in (p,*p.parents)) or p.stat().st_size>rc.MAX_FILE:
            raise ValueError("invalid_readiness_member")
        raw=p.read_bytes();entries.append(dict(path=rel,bytes=len(raw),sha256=sha256(raw).hexdigest()))
    statement=dict(version=VERSION,scope="delta_india_demo:XAUTUSD:shadow_only",
        rc_commit=RC_COMMIT,rc_bundle_sha256=RC_SHA,rc_manifest_sha256=RC_MANIFEST_SHA,
        readiness_files=entries,execution_effect="none",deployment_authorized=False,
        order_submission=False,independent_signature_verified=False)
    return dict(statement=statement,statement_sha256=sha256(rc.canonical(statement)).hexdigest())

def restore_check(source,target,data,*,quiescent=False,adapter_factory=None):
    """Rehearse isolated state restore and comparison; no code/service switch."""
    source=Path(source).absolute()
    if not source.name.startswith("v23-integration-") or any(q.is_symlink() for q in (source,*source.parents)) or quiescent is not True:
        raise ValueError("quiescent_isolated_namespace_required")
    if any(not (source/n).is_file() or (source/n).is_symlink() for n in rr.DATABASES):
        raise ValueError("missing_isolated_database")
    before={n:sha256((source/n).read_bytes()).hexdigest() for n in rr.DATABASES} if quiescent is True else {}
    restored=rr.restore_rehearsal(source,target,data,quiescent=quiescent,adapter_factory=adapter_factory)
    # Read the source snapshots directly, avoiding source initialization/writes.
    from .strategy_control import Registry
    registry=Registry(source/"settings.sqlite",account=data["account_id"],environment="delta_india_demo",symbol="XAUTUSD")
    matches=registry.snapshot()==restored.registry.snapshot() and registry.history()==restored.registry.history()
    for lane,engine in restored.engines.items():
        for name,table,cols in (("shadow-"+lane+".sqlite","snapshot","identity,state"),
            ("shadow-"+lane+".sqlite","trades","trade_id,family,closed_at,payload,review"),
            ("learning-"+lane+".sqlite","learning","*")):
            with closing(ro(source/name)) as a,closing(ro(Path(target)/name)) as b:
                matches=matches and a.execute(f"SELECT {cols} FROM {table} ORDER BY 1").fetchall()==b.execute(f"SELECT {cols} FROM {table} ORDER BY 1").fetchall()
    unchanged=before=={n:sha256((source/n).read_bytes()).hexdigest() for n in rr.DATABASES}
    return dict(status="matched" if matches and unchanged else "discrepancy",
        source_unchanged=unchanged,state_matches=matches,warnings=[] if matches and unchanged else [warn("restore_comparison_discrepancy")],
        operational_rollback_verified=False,execution_effect="none")
