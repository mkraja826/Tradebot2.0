"""Sanitized, bounded public-options dashboard snapshot. No broker access."""
import json, math, os, sqlite3, time
from decimal import Decimal, InvalidOperation
from pathlib import Path

SOURCE=Path("/var/lib/recover-options-v1-research")
EXPORT=Path("/var/lib/recover-options-dashboard/status.json")
MONITOR_SOURCE=Path("/var/lib/recover-options-monitor/latest.json")
MONITOR_EXPORT=Path("/var/lib/recover-options-dashboard/monitor.json")
MAX_ROWS=2000
MAX_BYTES=2_000_000

def num(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None

def read_status(path=EXPORT,now=None,monitor_path=MONITOR_EXPORT,evidence_path=None):
    from .dashboard_options_evidence import read_evidence, DEST
    evidence=read_evidence(DEST if evidence_path is None else evidence_path,now)
    now=int(time.time()) if now is None else now
    try:
        with open(path,"rb") as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError("oversize")
        doc=json.loads(raw)
        if doc.get("schema")!=1 or doc.get("execution_enabled") is not False:raise ValueError("schema")
        stamp=num(doc.get("completed_at"))
        if stamp is None or stamp>now+30:raise ValueError("timestamp")
        return dict(doc,available=True,stale=now-stamp>900,monitor=read_monitor(monitor_path,now),evidence=evidence)
    except (OSError,ValueError,TypeError,AttributeError):
        return dict(schema=1,available=False,stale=True,execution_enabled=False,
                    account_verified=False,reason="options_snapshot_unavailable",monitor=read_monitor(monitor_path,now))

def build(source=SOURCE):
    with open(source/"status.json","rb") as f:raw=f.read(65537)
    if len(raw)>65536:raise ValueError("oversize status")
    s=json.loads(raw)
    if s.get("mode")!="public_market_research" or s.get("execution_enabled") is not False:raise ValueError("unexpected mode")
    doc=dict(schema=1,completed_at=num(s.get("completed_at")),execution_enabled=False,
             account_verified=False,quote_units_verified=False,exchange_freshness_verified=False,
             archive=s.get("archive") if s.get("archive") in ("hourly_snapshot_saved","hourly_snapshot_already_saved","skipped_low_disk") else "unavailable",
             sources={},chain=[],chain_observed_at=None)
    for k in ("production_public","demo_public"):
        r=s.get(k)
        if isinstance(r,dict):
            doc["sources"][k]={x:num(r.get(x)) for x in ("contracts","btc","eth","valid_two_sided_quotes","delta_present","mark_vol_present","received_at")}
    path=source/"production_quotes.sqlite"
    if path.is_file():
        with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as db:
            stamp=db.execute("SELECT MAX(received_at) FROM option_snapshots").fetchone()[0]
            doc["chain_observed_at"]=stamp
            for (payload,) in db.execute("SELECT payload FROM option_snapshots WHERE received_at=? ORDER BY symbol LIMIT ?",(stamp,MAX_ROWS)):
                r=json.loads(payload)
                if r.get("underlying") not in ("BTC","ETH") or r.get("option_type") not in ("call_options","put_options"):continue
                if not isinstance(r.get("symbol"),str) or len(r["symbol"])>64 or not isinstance(r.get("expiry_code"),str) or len(r["expiry_code"])!=6 or not r["expiry_code"].isdigit():continue
                clean={k:r[k] for k in ("symbol","underlying","option_type","expiry_code")}
                clean.update({k:num(r.get(k)) for k in ("strike","spot","bid","ask","mark","mark_vol_raw","delta","gamma","theta","vega","rho","oi","volume","relative_spread")})
                clean["valid_quote"]=r.get("valid_quote") is True
                doc["chain"].append(clean)
    return doc

def publish(source=SOURCE,dest=EXPORT):
    import tempfile
    doc=build(source)
    data=json.dumps(doc,allow_nan=False,separators=(",",":")).encode()
    if len(data)>MAX_BYTES:raise ValueError("oversize export")
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".options-")
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.chmod(tmp,0o644);os.replace(tmp,dest)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def monitor_view(doc,now):
    if not isinstance(doc,dict) or doc.get("mode")!="scheduled_read_only_monitor" or doc.get("execution_enabled") is not False or doc.get("autonomous_ready") is not False:
        raise ValueError("monitor schema")
    stamp=num(doc.get("observed_at"))
    if stamp is None or stamp>now+30:raise ValueError("monitor timestamp")
    if now-stamp>1200:return dict(available=False,stale=True,execution_enabled=False,reason="monitor_stale")
    if doc.get("account_suffix")!="4574" or doc.get("error_type"):
        return dict(available=False,stale=False,execution_enabled=False,reason="monitor_capture_unavailable")
    balance=Decimal(str(doc["available_usd"]))
    if not balance.is_finite() or not 0<=balance<=Decimal("1000000000"):raise ValueError("wallet")
    counts={k:doc.get(k) for k in ("positions","pending_orders","lifecycle_events")}
    if any(type(v) is not int or not 0<=v<=10000 for v in counts.values()):raise ValueError("counts")
    return dict(available=True,stale=False,observed_at=stamp,environment="delta-india-demo",
                account_suffix="4574",available_usd=float(balance),**counts,
                diagnostic_ready=doc.get("diagnostic_ready") is True,
                lifecycle_review=doc.get("lifecycle_review") is not False,
                closure_reconciled=doc.get("closure_status") in ("external_closure_reconciled","journal_closure_reconciled"),
                execution_enabled=False,autonomous_ready=False)

def read_monitor(path=MONITOR_EXPORT,now=None):
    now=int(time.time()) if now is None else now
    try:
        with open(path,"rb") as f:raw=f.read(32769)
        if len(raw)>32768:raise ValueError("monitor size")
        return monitor_view(json.loads(raw),now)
    except (OSError,ValueError,TypeError,AttributeError,KeyError,InvalidOperation):
        return dict(available=False,stale=True,execution_enabled=False,reason="monitor_unavailable")

def publish_monitor(source=MONITOR_SOURCE,dest=MONITOR_EXPORT,gid=None):
    """Export only allowlisted fields, never raw reports. Private file; no
    account data in the public chain export. Requires an explicit dashboard group."""
    import tempfile
    if type(gid) is not int or gid<=0:raise ValueError("explicit dashboard group required")
    now=int(time.time())
    view=read_monitor(source,now)
    if view.get("available"):
        doc=dict(mode="scheduled_read_only_monitor",observed_at=view["observed_at"],
            account_suffix=view["account_suffix"],available_usd=view["available_usd"],
            positions=view["positions"],pending_orders=view["pending_orders"],lifecycle_events=view["lifecycle_events"],
            diagnostic_ready=view["diagnostic_ready"],lifecycle_review=view["lifecycle_review"],
            closure_status="external_closure_reconciled" if view["closure_reconciled"] else "unavailable",
            execution_enabled=False,autonomous_ready=False)
    else:
        doc=dict(mode="scheduled_read_only_monitor",observed_at=now,
                 error_type="Unavailable",execution_enabled=False,autonomous_ready=False)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,prefix=".monitor-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(json.dumps(doc,allow_nan=False,separators=(",",":")).encode())
            f.flush();os.fsync(f.fileno())
            os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),0o640)
        os.replace(tmp,dest)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

if __name__=="__main__":publish()
