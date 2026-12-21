"""Append-only observations of completed Gold cycles. No submission capability."""
from copy import deepcopy
from datetime import date
from contextlib import closing, contextmanager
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


def secure(path,*,create=False,optional=False):
    """Require a private canonical directory before touching any evidence."""
    path=path.absolute()
    parent=path.parent
    if parent.resolve()!=parent:raise PermissionError("noncanonical path")
    if create:parent.mkdir(mode=0o700,exist_ok=True)
    directory=parent.lstat()
    if not stat.S_ISDIR(directory.st_mode) or (os.name=="posix" and
        (directory.st_uid!=os.geteuid() or directory.st_mode & 0o077)):
        raise PermissionError("private directory required")
    try:s=path.lstat()
    except FileNotFoundError:
        if create:
            os.close(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
            s=path.lstat()
        elif optional:return
        else:raise
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or path.resolve()!=path or
        os.name=="posix" and (s.st_uid!=os.geteuid() or s.st_mode & 0o077)):
        raise PermissionError("untrusted evidence")


class Store:
    def check(self,create=False):
        secure(self.path,create=create)
        for suffix in ("-journal","-shm","-wal"):
            secure(Path(str(self.path)+suffix),optional=True)

    @contextmanager
    def reader(self):
        self.check()
        with closing(sqlite3.connect(self.path.absolute().as_uri()+"?mode=ro",uri=True,timeout=.1)) as db:
            db.execute("pragma query_only=ON")
            if (db.execute("pragma application_id").fetchone()[0]!=APP or
                db.execute("pragma user_version").fetchone()[0]!=1):
                raise ValueError("wrong database")
            yield db

    def __init__(self, path=PATH, *, days=7, mib=256, reserve=1024):
        if not 1 <= days <= 60 or not 1 <= mib <= 512 or reserve < 0:
            raise ValueError("invalid retention")
        self.path, self.days, self.mib, self.reserve = Path(path), days, mib, reserve

    def connect(self):
        if shutil.disk_usage(self.path.parent.parent).free < self.reserve*MIB:
            raise OSError("low_space")
        self.check(create=True)
        db = sqlite3.connect(self.path, timeout=.15)
        try:
            app = db.execute("pragma application_id").fetchone()[0]
            if app != APP and (app or db.execute("select count(*) from sqlite_master").fetchone()[0]):
                raise ValueError("foreign database")
            pages = self.mib*MIB//db.execute("pragma page_size").fetchone()[0]
            if db.execute(f"pragma max_page_count={pages}").fetchone()[0]!=pages:
                raise ValueError("cap_resize_required")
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
            db.execute("""CREATE TABLE IF NOT EXISTS coverage(
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),saved INTEGER,expired INTEGER,
                evicted INTEGER,session TEXT,starts INTEGER,drops INTEGER,errors INTEGER,
                incomplete INTEGER,last_drop INTEGER,last_error INTEGER,last_incomplete INTEGER)""")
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
            expired=db.execute("delete from scans where at<?",(row["at"]-86400*self.days,)).rowcount
            # Evict only as much as this insert needs. Roll back the whole
            # transaction if SQLite cannot fit the payload and index splits.
            evicted=0
            page=db.execute("pragma page_size").fetchone()[0]
            ceiling=db.execute("pragma max_page_count").fetchone()[0]
            room=(len(body)+page-1)//page+12
            while True:
                used=db.execute("pragma page_count").fetchone()[0]-db.execute("pragma freelist_count").fetchone()[0]
                if used+room<=ceiling:break
                if not db.execute("delete from scans where id=(select id from scans order by at,id limit 1)").rowcount:break
                evicted+=1
            w=row.get("writer") or {}
            db.execute("insert or ignore into coverage values(1,0,0,0,NULL,0,0,0,0,0,0,0)")
            prev,drop,error,inc=db.execute("select session,last_drop,last_error,last_incomplete from coverage").fetchone()
            different=prev!=w.get("session")
            if different:drop=error=inc=0
            counts=[w.get(k,0) for k in ("dropped","failed","incomplete")]
            delta=[max(0,n-p) for n,p in zip(counts,(drop,error,inc))]
            db.execute("""update coverage set saved=saved+1,expired=expired+?,evicted=evicted+?,
                session=?,starts=starts+?,drops=drops+?,errors=errors+?,incomplete=incomplete+?,
                last_drop=?,last_error=?,last_incomplete=? where singleton=1""",
                (expired,evicted,w.get("session"),int(different),*delta,*counts))
            db.execute("insert into scans(at,boundary,outcome,payload) values(?,?,?,?)",
                       (row["at"], row.get("boundary"), row.get("status"), body))

            ref=row.get("cost") or {}
            if ref.get("attempt_bound") is True and ref.get("entry_key") and ref.get("reference") is not None:
                leg="entry" if ref["command"]=="entry" else "exit"
                db.execute("insert into refs values(last_insert_rowid(),?,?)",(ref["entry_key"],leg))

    def references(self,entry_key,*,binding=None):
        with self.reader() as db:
            found={}
            for leg,raw in db.execute("select leg,payload from refs join scans on id=scan where entry_key=? order by id",(entry_key,)):
                row=decode(raw)
                if binding and (row.get("account_scope"),row.get("release"))!=binding:continue
                ref=row["cost"]
                found[leg]=ref if leg not in found else None
            return {k:v for k,v in found.items() if v and v.get("attempt_bound") is True}

    def recent(self, limit=50):
        with self.reader() as db:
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
    def __init__(self, store, capacity=2, scope=None, journal=None, unit=None):
        # Compatibility arguments are intentionally never retained. No journal capability.
        if type(capacity) is not int or not 1<=capacity<=2:
            raise ValueError("bounded queue required")
        self.session=str(time.time_ns())
        self.number=self.delayed=self.incomplete=0
        self.active_since=None
        self.worker=None
        self.drop_reason=None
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
        self.number+=1
        now=time.monotonic()
        if self.stop.is_set() or self.worker is not None and not self.worker.is_alive():
            self.dropped+=1
            self.drop_reason="worker_stopped"
        elif len(context.get("bars",()))>2000:
            self.dropped+=1
            self.drop_reason="oversized_frame"
        else:
            try:
                self.queue.put_nowait((event,context,now,self.number))
            except Full:
                self.dropped+=1
                self.drop_reason="queue_full"
        return dict(schema=SCHEMA, last_persisted=self.last, failed=self.failed,
                    worker_alive=bool(self.worker and self.worker.is_alive()),
                    delayed=self.delayed,incomplete=self.incomplete,drop_reason=self.drop_reason,
                    pending_seconds=round(max(0,now-(self.active_since or now)),3),
                    dropped=self.dropped, queued=self.queue.qsize(), error=self.error,
                    retention_days=getattr(self.store,"days",None), limit_mib=getattr(self.store,"mib",None))

    def process(self, item):
        try:
            row = record(*item[:2])
            lag=time.monotonic()-item[2] if len(item)>2 else 0
            if lag>15:self.delayed+=1
            row["writer"]=dict(sequence=item[3] if len(item)>3 else None,lag_seconds=round(lag,3),
                               dropped=self.dropped,failed=self.failed,delayed=self.delayed)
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
                from .cost_evidence import decision
                row["cost"]=decision(row,item[1])
            except Exception as exc:row["cost_warning"]=type(exc).__name__
            try:
                from .management_evidence import capture
                m=row["management"]=capture(item[1],item[0])
                if m.get("kind"):
                    row["command_states"]=[dict(kind=m["kind"],command=m["command"],
                        state=m.get("outcome") or "unconfirmed",at=row["at"])]
            except Exception as exc:row["management_warning"]=type(exc).__name__
            row["incomplete"]=bool(any(k.endswith("_warning") for k in row)
                or any(row.get(k,{}).get("status")=="unknown" for k in ("continuity","anomaly"))
                or row.get("management",{}).get("reconstruction") not in (None,"native_observer")
                or any(d.get("decisive",{}).get("status") not in (None,"declined")
                       for f in row["families"] for d in f.get("directions",())))
            if row["incomplete"]:self.incomplete+=1
            row["writer"].update(session=self.session,incomplete=self.incomplete)
            self.store.append(row)
            self.last, self.error = row["at"], None
            self.written += 1
        except Exception as exc:
            self.failed += 1
            self.error = "low_space" if exc.args == ("low_space",) else type(exc).__name__

    def shutdown(self,timeout=1.0):
        """Called only once the controller has stopped. Never wait for the disk."""
        self.stop.set()
        if self.worker:self.worker.join(timeout=max(0,min(1,timeout)))
        pending=self.queue.unfinished_tasks
        return dict(status="evidence_shutdown",undrained=pending,written=self.written,
                    failed=self.failed,dropped=self.dropped,incomplete=self.incomplete,
                    worker_alive=bool(self.worker and self.worker.is_alive()))

    def run(self):
        from queue import Empty
        while not self.stop.is_set() or not self.queue.empty():
            try:
                item = self.queue.get(timeout=.5)
            except Empty:
                continue
            try:
                self.active_since=item[2]
                self.process(item)
            except Exception as exc:
                self.failed+=1
                self.error=type(exc).__name__
            finally:
                self.active_since=None
                self.queue.task_done()
            del item
