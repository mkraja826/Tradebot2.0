"""Local durable intent tracking; does not submit exchange orders."""
import hashlib,json,sqlite3
from pathlib import Path

class OrderJournal:
    def __init__(self,directory,account_id):
        if not isinstance(account_id,str) or not account_id.strip():
            raise ValueError("explicit account required")
        self.account=account_id
        root=Path(directory)
        root.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(root/"btc_v3_demo_orders.sqlite3",timeout=10)
        self.db.execute("PRAGMA synchronous=FULL")
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS binding (id INTEGER PRIMARY KEY CHECK(id=1), account TEXT NOT NULL)")
            self.db.execute("INSERT OR IGNORE INTO binding VALUES (1,?)",(account_id,))
            mismatch=self.db.execute("SELECT account FROM binding WHERE id=1").fetchone()[0]!=account_id
            self.db.execute("CREATE TABLE IF NOT EXISTS intents (id TEXT PRIMARY KEY, event TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, state TEXT NOT NULL)")
        if mismatch:
            self.db.close()
            raise ValueError("journal account mismatch")
    def reserve(self,event,payload):
        if not isinstance(event,str) or not event or payload.get("symbol")!="BTCUSD":
            raise ValueError("invalid BTC intent")
        raw=json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False)
        oid="rv3"+hashlib.sha256(json.dumps([self.account,event]).encode()).hexdigest()[:24]
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO intents VALUES (?,?,?,?)",(oid,event,raw,"reserved"))
            row=self.db.execute("SELECT id,payload,state FROM intents WHERE event=?",(event,)).fetchone()
            if row is None or row[:2]!=(oid,raw):
                raise ValueError("conflicting order intent")
        return oid,row[2]
    def claim(self,oid):
        # Commit uncertain state BEFORE any network submission.
        with self.db:
            return self.db.execute("UPDATE intents SET state='uncertain' WHERE id=? AND state='reserved' AND NOT EXISTS (SELECT 1 FROM intents WHERE state='uncertain')",(oid,)).rowcount==1
    def resolve(self,oid,state):
        if state not in ("confirmed","rejected"):
            raise ValueError("invalid terminal state")
        with self.db:
            if self.db.execute("UPDATE intents SET state=? WHERE id=? AND state='uncertain'",(state,oid)).rowcount!=1:
                raise ValueError("intent not awaiting reconciliation")
    def owned_ids(self):
        return {row[0] for row in self.db.execute("SELECT id FROM intents WHERE state IN ('uncertain','confirmed')")}
    def pending(self):
        return self.db.execute("SELECT id,event,payload,state FROM intents WHERE state IN ('reserved','uncertain') ORDER BY rowid").fetchall()
    def close(self):
        self.db.close()
