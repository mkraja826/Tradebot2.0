"""M19: isolated demo strategy settings, no engine lifecycle or order authority."""
import os
import sqlite3
from pathlib import Path
from contextlib import contextmanager

VERSION="gold-v23-control.1"
APP_ID=0x47562319
DEFAULTS={
    "mark_trend_pullback":100,"mark_swing_continuation":90,
    "mark_structure_breakout":85,"mark_volatility_expansion":70,
    "mark_vwap_mean_reversion":70,"mark_opening_range_breakout":80,
}
MODES=("enabled","shadow","disabled")

class Invalid(ValueError): pass
class Conflict(ValueError): pass

class Registry:
    def __init__(self,path,*,account,environment,symbol):
        if (environment!="delta_india_demo" or symbol!="XAUTUSD"
            or not isinstance(account,str) or not account.strip() or len(account)>128):
            raise Invalid("invalid_demo_scope")
        self.path=Path(path).absolute()
        self.account=account
        if self.path.is_symlink():
            raise Invalid("symlink_policy_path")
    @contextmanager
    def transaction(self,write=False,initialize=False):
        if self.path.is_symlink():
            raise Invalid("symlink_policy_path")
        uri=self.path.as_uri()+("?mode=rw" if write else "?mode=ro")
        db=sqlite3.connect(uri,uri=True,timeout=5,isolation_level=None)
        try:
            if not initialize:
                if db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID or db.execute("PRAGMA user_version").fetchone()[0]!=1:
                    raise Invalid("foreign_or_unsupported_policy")
            if write:
                db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if not initialize:
                if db.execute("SELECT account,environment,symbol FROM head WHERE id=1").fetchone()!=(self.account,"delta_india_demo","XAUTUSD"):
                    raise Invalid("policy_scope_mismatch")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()
    def initialize(self,*,initial_modes):
        """Explicit offline creation only; no default or migration of V2.2."""
        if (not isinstance(initial_modes,dict) or set(initial_modes)!=set(DEFAULTS)
            or any(v not in MODES for v in initial_modes.values())):
            raise Invalid("explicit_six_modes_required")
        fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with self.transaction(write=True,initialize=True) as db:
            db.execute("CREATE TABLE head(id INTEGER PRIMARY KEY CHECK(id=1),account TEXT NOT NULL,environment TEXT NOT NULL,symbol TEXT NOT NULL,revision INTEGER NOT NULL)")
            db.execute("CREATE TABLE settings(family TEXT PRIMARY KEY,mode TEXT NOT NULL CHECK(mode IN ('enabled','shadow','disabled')),risk_percent INTEGER NOT NULL CHECK(risk_percent BETWEEN 1 AND 100)) WITHOUT ROWID")
            db.execute("CREATE TABLE audit(revision INTEGER PRIMARY KEY,actor TEXT NOT NULL,family TEXT NOT NULL,old_mode TEXT NOT NULL,new_mode TEXT NOT NULL,old_risk INTEGER NOT NULL,new_risk INTEGER NOT NULL,changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            db.execute("INSERT INTO head VALUES(1,?,?,?,0)",(self.account,"delta_india_demo","XAUTUSD"))
            db.executemany("INSERT INTO settings VALUES(?,?,?)",[(k,initial_modes[k],v) for k,v in DEFAULTS.items()])
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")
            return self._read(db)
    def _read(self,db):
        row=db.execute("SELECT revision FROM head WHERE id=1").fetchone()
        data={k:{"mode":m,"risk_percent":r} for k,m,r in db.execute("SELECT family,mode,risk_percent FROM settings")}
        if (row is None or type(row[0]) is not int or row[0]<0 or set(data)!=set(DEFAULTS)
            or any(v["mode"] not in MODES or type(v["risk_percent"]) is not int
                   or not 1<=v["risk_percent"]<=100 for v in data.values())):
            raise Invalid("invalid_policy")
        return dict(version=VERSION,revision=row[0],environment="delta_india_demo",symbol="XAUTUSD",settings=data)
    def snapshot(self):
        with self.transaction() as db:
            return self._read(db)
    def change(self,family,mode,risk_percent,*,expected_revision,actor):
        if (not isinstance(family,str) or family not in DEFAULTS or mode not in MODES
            or type(risk_percent) is not int or not 1<=risk_percent<=100
            or type(expected_revision) is not int or expected_revision<0
            or not isinstance(actor,str) or not actor.strip() or len(actor)>128):
            raise Invalid("invalid_change")
        with self.transaction(write=True) as db:
            before=self._read(db)
            if before["revision"]!=expected_revision:
                raise Conflict("stale_revision")
            old=before["settings"][family]
            if old==dict(mode=mode,risk_percent=risk_percent):
                return before
            rev=expected_revision+1
            db.execute("UPDATE settings SET mode=?,risk_percent=? WHERE family=?",(mode,risk_percent,family))
            db.execute("UPDATE head SET revision=? WHERE id=1",(rev,))
            db.execute("INSERT INTO audit(revision,actor,family,old_mode,new_mode,old_risk,new_risk) VALUES(?,?,?,?,?,?,?)",
                       (rev,actor,family,old["mode"],mode,old["risk_percent"],risk_percent))
            return self._read(db)
    def history(self,*,before=None,limit=50):
        if (before is not None and (type(before) is not int or before<1)
            or type(limit) is not int or not 1<=limit<=100):
            raise Invalid("invalid_history_query")
        with self.transaction() as db:
            self._read(db)
            names=("revision","actor","family","old_mode","new_mode","old_risk","new_risk","changed_at")
            rows=db.execute("SELECT * FROM audit WHERE (? IS NULL OR revision<?) ORDER BY revision DESC LIMIT ?",(before,before,limit)).fetchall()
            return [dict(zip(names,r)) for r in rows]
    def research_inputs(self):
        """Snapshot for future M13/M14/M16 callers, never applied to V2.2."""
        p=self.snapshot()
        return p["revision"],{k:v["mode"] for k,v in p["settings"].items()},tuple((k,p["settings"][k]["risk_percent"]/100) for k in DEFAULTS)

