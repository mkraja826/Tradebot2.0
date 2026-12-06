"""Sanitized, bounded public-options dashboard snapshot. No broker access."""
import json, math, os, sqlite3, time
from pathlib import Path

SOURCE=Path("/var/lib/recover-options-v1-research")
EXPORT=Path("/var/lib/recover-options-dashboard/status.json")
MAX_ROWS=2000
MAX_BYTES=2_000_000

def num(v):
    return v if type(v) in (int,float) and math.isfinite(v) else None

def read_status(path=EXPORT,now=None):
    now=int(time.time()) if now is None else now
    try:
        with open(path,"rb") as f:raw=f.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError("oversize")
        doc=json.loads(raw)
        if doc.get("schema")!=1 or doc.get("execution_enabled") is not False:raise ValueError("schema")
        stamp=num(doc.get("completed_at"))
        if stamp is None or stamp>now+30:raise ValueError("timestamp")
        return dict(doc,available=True,stale=now-stamp>900)
    except (OSError,ValueError,TypeError,AttributeError):
        return dict(schema=1,available=False,stale=True,execution_enabled=False,
                    account_verified=False,reason="options_snapshot_unavailable")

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

if __name__=="__main__":publish()
