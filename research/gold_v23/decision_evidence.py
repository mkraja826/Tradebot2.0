"""Append-only observations of completed Gold cycles. No submission capability."""
from copy import deepcopy
from datetime import date
from contextlib import closing
from dataclasses import asdict
import json
import os
from pathlib import Path
from queue import Queue, Full
import shutil
import sqlite3
import stat
import threading
import time
import zlib

SCHEMA = "gold-evidence.1"
APP = 0x47453136
# Admin reuses an exact four-file execution namespace. Keep telemetry in
# the existing writable status namespace, outside all checkpoint journals.
PATH = Path("/var/lib/recover-trading/gold-v2-mark-execution/evidence-v106/scans.sqlite")
MIB = 1024 * 1024


def encode(value):
    def special(x):
        if isinstance(x, date):return x.isoformat()
        raise TypeError("unserializable evidence")
    raw=json.dumps(value, separators=(",", ":"), allow_nan=False,default=special).encode()
    if len(raw)>=524288:raise ValueError("oversized")
    return zlib.compress(raw, 3)


def decode(blob):
    data = zlib.decompressobj()
    raw = data.decompress(blob, 524288)
    if not data.eof or data.unused_data:
        raise ValueError("invalid evidence")
    return json.loads(raw)


def secure(path):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if path.parent.resolve() != path.absolute().parent:
        raise PermissionError("untrusted directory")
    if not path.exists():
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    for p in (path.parent, path):
        s = p.lstat()
        if p == path and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1):
            raise PermissionError("untrusted evidence")
        if os.name == "posix" and (s.st_uid != os.geteuid() or s.st_mode & 0o077):
            raise PermissionError("private evidence only")


class Store:
    def __init__(self, path=PATH, *, days=7, mib=256, reserve=1024):
        if not 1 <= days <= 60 or not 1 <= mib <= 512 or reserve < 0:
            raise ValueError("invalid retention")
        self.path, self.days, self.mib, self.reserve = Path(path), days, mib, reserve

    def connect(self):
        if shutil.disk_usage(self.path.parent.parent).free < self.reserve*MIB:
            raise OSError("low_space")
        secure(self.path)
        db = sqlite3.connect(self.path, timeout=.15)
        try:
            app = db.execute("pragma application_id").fetchone()[0]
            if app != APP and (app or db.execute("select count(*) from sqlite_master").fetchone()[0]):
                raise ValueError("foreign database")
            pages = self.mib*MIB//db.execute("pragma page_size").fetchone()[0]
            db.execute(f"pragma max_page_count={pages}")
            if not app:
                db.executescript(f"""BEGIN;
                CREATE TABLE scans(id INTEGER PRIMARY KEY, at INTEGER NOT NULL, boundary INTEGER,
                  outcome TEXT, payload BLOB NOT NULL);
                CREATE TABLE refs(scan INTEGER PRIMARY KEY REFERENCES scans(id) ON DELETE CASCADE,
                  entry_key TEXT NOT NULL,leg TEXT NOT NULL);
                CREATE INDEX ref_lookup ON refs(entry_key,leg);
                CREATE INDEX by_time ON scans(at,id);
                CREATE INDEX by_boundary ON scans(boundary,id);
                CREATE INDEX by_outcome ON scans(outcome,at);
                PRAGMA application_id={APP};
                PRAGMA user_version=1;
                COMMIT;""")
            if db.execute("pragma user_version").fetchone()[0] != 1:
                raise ValueError("unsupported evidence version")
            db.execute("pragma foreign_keys=ON")
            return db
        except Exception:
            db.close()
            raise

    def append(self, row):
        body = encode(row)
        if len(body) > 65536:
            raise ValueError("evidence oversized")
        with closing(self.connect()) as db, db:
            db.execute("delete from scans where at<?", (row["at"]-86400*self.days,))
            # Evict only this observer's cache. Operational and recovery journals are separate.
            used = db.execute("pragma page_count").fetchone()[0]-db.execute("pragma freelist_count").fetchone()[0]
            if used > .92*db.execute("pragma max_page_count").fetchone()[0]:
                db.execute("delete from scans where id in (select id from scans order by at,id limit 256)")
            db.execute("insert into scans(at,boundary,outcome,payload) values(?,?,?,?)",
                       (row["at"], row.get("boundary"), row.get("status"), body))

            ref=row.get("cost") or {}
            if ref.get("entry_key") and ref.get("reference") is not None:
                leg="entry" if ref["command"]=="entry" else "exit"
                db.execute("insert into refs values(last_insert_rowid(),?,?)",(ref["entry_key"],leg))

    def references(self,entry_key):
        if not self.path.exists():return {}
        with closing(sqlite3.connect(self.path.absolute().as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
            return {leg:decode(raw)["cost"] for leg,raw in db.execute(
                "select leg,payload from refs join scans on id=scan where entry_key=? order by id",(entry_key,))}

    def recent(self, limit=50):
        with closing(sqlite3.connect(self.path.absolute().as_uri()+"?mode=ro", uri=True, timeout=.1)) as db:
            db.execute("pragma query_only=ON")
            if db.execute("pragma application_id").fetchone()[0] != APP:
                raise ValueError("wrong database")
            return [decode(r[0]) for r in db.execute("select payload from scans order by id desc limit ?",
                                                     (max(1,min(limit,2000)),))]


def record(event, context):
    quote = event.get("quote") or {}
    market = event.get("market") or {}
    at = event["observed_at"]
    row = dict(schema=SCHEMA, at=at, boundary=market.get("boundary"),
               release=event.get("release_identity"), quote=quote,
               quote_age=at-quote["observed_at"] if quote.get("observed_at") is not None else None,
               status=event["status"], effect=event.get("execution_effect"),
               policy_revision=event.get("policy_revision"), selection=event.get("selection"),
               families=deepcopy(event.get("family_evaluations", [])), regime=event.get("regime"),
               warnings=[w.get("code") for w in event.get("warnings",[]) if isinstance(w,dict)])
    if "native" in context:
        features, economics, candidates, policy = context["native"]
        account=event.get("account",{})
        row["capital"]={k:account[k] for k in ("equity_usd","available_margin_usd","leverage") if k in account}
        if context.get("macro") is not None:
            try:
                macro=asdict(context["macro"])
                encode(macro)
                row["macro"]=macro
            except Exception:row["macro_warning"]="unavailable"
        row.update(features=asdict(features), economics=asdict(economics),
                   policy=asdict(policy), candidates=[asdict(c) for c in candidates])
        from .planner_diagnostics import annotate
        annotate(row,candidates,economics)
        row["consumed"]=event.get("consumed_signals",[])
        row["ranking"]=[]
        ranked={(f["family"],d["side"]):d["score"] for f in row["families"]
                for d in f.get("directions",()) if d.get("score") is not None}
        if ranked:
            from .arbitration import arbitrate
            eligible=tuple(c for c in candidates if (c.family,c.setup.side) not in row["consumed"])
            ar=arbitrate(features,economics,eligible,modes={f["family"]:f["mode"] for f in row["families"]},
                         macro=context.get("macro"))
            if {(r.family,r.side):r.score for r in ar.ranked}==ranked:
                row["ranking"]=[dict(rank=i,family=r.family,side=r.side,score=r.score,
                    rr=r.net_reward_risk) for i,r in enumerate(ar.ranked,1)]
            else:row["rank_warning"]="replay_mismatch"
    return row


class Observer:
    def __init__(self, store, capacity=12, scope=None, journal=None, unit=None):
        self.journal,self.unit,self.next_cost=journal,unit,0
        from .continuity_evidence import Coverage
        self.coverage, self.scope = Coverage(), scope
        self.store, self.queue = store, Queue(capacity)
        self.failed = self.dropped = self.written = 0
        self.error = self.last = None
        self.stop = threading.Event()

    def start(self):
        self.worker = threading.Thread(target=self.run, daemon=True, name="gold-evidence")
        self.worker.start()

    def offer(self, event, context):
        try:
            self.queue.put_nowait((event, context))
        except Full:
            self.dropped += 1
        return dict(schema=SCHEMA, last_persisted=self.last, failed=self.failed,
                    dropped=self.dropped, queued=self.queue.qsize(), error=self.error,
                    retention_days=getattr(self.store,"days",None), limit_mib=getattr(self.store,"mib",None))

    def process(self, item):
        try:
            row = record(*item)
            if self.scope:
                from hashlib import sha256
                row["account_scope"]=sha256(("report-v1/"+self.scope.account_id).encode()).hexdigest()
            bars=item[1].get("bars")
            if bars:
                try:row["continuity"]=self.coverage.observe(bars,row["at"],self.scope)
                except Exception as exc:row["continuity"]=dict(status="unknown",error=type(exc).__name__)
                try:
                    from .candle_observer import observe
                    row["anomaly"]=observe(bars,row["continuity"])
                except Exception as exc:row["anomaly"]=dict(status="unknown",error=type(exc).__name__)
            try:
                from .cost_evidence import decision,closures
                row["cost"]=decision(row,item[1])
                if self.journal and row["at"]>=self.next_cost:
                    row["closed_costs"]=closures(self.journal,self.store,self.unit)
                    self.next_cost=row["at"]+60
            except Exception as exc:row["cost_warning"]=type(exc).__name__
            try:
                from .management_evidence import capture,ledger
                row["management"]=capture(item[1],item[0])
                if self.journal:
                    changes=list(ledger(self.journal))
                    if changes!=getattr(self,"previous",None):row["command_states"]=changes
            except Exception as exc:row["management_warning"]=type(exc).__name__
            self.store.append(row)
            if "command_states" in row:self.previous=row["command_states"]
            self.last, self.error = row["at"], None
            self.written += 1
        except Exception as exc:
            self.failed += 1
            self.error = "low_space" if exc.args == ("low_space",) else type(exc).__name__

    def run(self):
        from queue import Empty
        while not self.stop.is_set() or not self.queue.empty():
            try:
                item = self.queue.get(timeout=.5)
            except Empty:
                continue
            try:
                self.process(item)
            finally:
                self.queue.task_done()
            del item
