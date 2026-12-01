"""Independent inspection of simulated decisions and bounded event journal."""
import json
import sqlite3
import time
from pathlib import Path

LIMIT=4096
MAX_EVENT=8192

def inspect_decision(event):
    signal=event["signal"]
    issues=[]
    if event["decision_day"]>=event["day"]:
        issues.append("noncausal_decision")
    if signal.get("execution_eligible") is not False:
        issues.append("execution_eligibility_violation")
    if not signal.get("reason") or not isinstance(signal.get("checks"),dict):
        issues.append("missing_condition_evidence")
    if pos:=event.get("opened"):
        s=pos["side"]
        if s*(pos["entry"]-pos["stop"])<=0 or s*(pos["target"]-pos["entry"])<=0:
            issues.append("invalid_bracket")
        if s*(pos["stop"]-event["liquidation_mark"])<=0:
            issues.append("stop_beyond_liquidation")
    return {"issues":issues,"unavailable_inputs":signal.get("missing_inputs",[]),"decision":event}

class Journal:
    def __init__(self,directory):
        root=Path(directory)
        root.mkdir(parents=True,exist_ok=True)
        file=root/"btc-v2-events.sqlite3"
        if file.is_symlink():
            raise ValueError("invalid journal path")
        self.db=sqlite3.connect(file)
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA max_page_count=16384")
        self.db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,ts REAL,source TEXT,body TEXT)")
    def write(self,source,report):
        raw=json.dumps(report,allow_nan=False,separators=(",",":"))
        if len(raw.encode())>MAX_EVENT:
            raise ValueError("event too large")
        with self.db:
            self.db.execute("INSERT INTO events(ts,source,body) VALUES(?,?,?)",(time.time(),source,raw))
            self.db.execute("DELETE FROM events WHERE id <= (SELECT MAX(id) FROM events)-?",(LIMIT,))
    def close(self):
        self.db.close()

def health(directory):
    file=Path(directory)/"btc-v2-events.sqlite3"
    if not file.is_file():
        return {"status":"missing_journal"}
    db=sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True)
    try:
        states={}
        for name,stamp,body in db.execute("SELECT source,ts,body FROM events WHERE id IN "
                    "(SELECT MAX(id) FROM events GROUP BY source)"):
            states[name]={"age_seconds":time.time()-stamp,"status":json.loads(body).get("status")}
        limits={"market":180,"book":90,"flow":90,"liquidations":90,"context":8*3600,"decision":8*3600,"delta/ob_updates":90,"delta/trades":90}
        ok=all(name in states and 0<=states[name]["age_seconds"]<=limit and
               states[name]["status"] in ("complete","observed","message_received")
               for name,limit in limits.items())
        return {"status":"healthy" if ok else "degraded","sources":states}
    finally:
        db.close()
