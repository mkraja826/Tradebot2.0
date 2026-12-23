"""Durable demo order records. No network or exchange mutations."""
import sqlite3,json
from contextlib import contextmanager
from dataclasses import asdict
from .acknowledgement import acknowledge

class ExecutionLedger:
    def __init__(self,path):
        self.path=str(path)
        with self.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS demo_orders(
                client_id TEXT PRIMARY KEY, ny_date TEXT UNIQUE NOT NULL,
                payload TEXT NOT NULL, state TEXT NOT NULL,
                acknowledgement TEXT, order_id INTEGER UNIQUE)""")
    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=10)
        c.row_factory=sqlite3.Row
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        except BaseException:
            c.rollback();raise
        finally:c.close()
    def reserve(self,ny_date,payload):
        cid=payload["client_order_id"]
        if cid!="cg-"+ny_date.strftime("%Y%m%d"):
            raise ValueError("Date and client ID mismatch")
        data=json.dumps(payload,sort_keys=True,allow_nan=False)
        with self.db() as c:
            return c.execute("INSERT OR IGNORE INTO demo_orders VALUES(?,?,?,'reserved',NULL,NULL)",
                (cid,ny_date.isoformat(),data)).rowcount==1
    def get(self,cid):
        with self.db() as c:
            row=c.execute("SELECT * FROM demo_orders WHERE client_id=?",(cid,)).fetchone()
            return dict(row) if row else None
    def claim(self,cid):
        """Claim once before a submission attempt; uncertainty is durable."""
        with self.db() as c:
            return c.execute("UPDATE demo_orders SET state='uncertain' WHERE client_id=? AND state='reserved'",(cid,)).rowcount==1
    def record(self,cid,row):
        with self.db() as c:
            old=c.execute("SELECT * FROM demo_orders WHERE client_id=?",(cid,)).fetchone()
            if old is None or old["state"]=="reserved":raise ValueError("No submission attempt")
            ack=acknowledge(json.loads(old["payload"]),row)
            if old["order_id"] is not None and old["order_id"]!=ack.order_id:raise ValueError("Order ID changed")
            if old["acknowledgement"]:
                prev=json.loads(old["acknowledgement"])
                if ack.filled<prev["filled"]:raise ValueError("Fill quantity regressed")
                if prev["state"] in ("closed","cancelled","canceled") and (ack.state!=prev["state"] or ack.filled!=prev["filled"]):
                    raise ValueError("Terminal order changed")
            c.execute("UPDATE demo_orders SET state=?,acknowledgement=?,order_id=? WHERE client_id=?",
                (ack.state,json.dumps(asdict(ack),default=str,sort_keys=True),ack.order_id,cid))
            return ack

    def abandon_reserved(self, cid):
        """Retire an unclaimed reservation without resubmission."""
        with self.db() as c:
            return c.execute(
                "UPDATE demo_orders SET state='abandoned' "
                "WHERE client_id=? AND state='reserved'",
                (cid,)
            ).rowcount == 1

    def unresolved(self):
        """Return unresolved order records for recovery inspection."""
        with self.db() as c:
            rows = c.execute(
                """SELECT * FROM demo_orders
                   WHERE state IN ('reserved', 'uncertain', 'open', 'pending')
                   ORDER BY ny_date"""
            ).fetchall()
            return [dict(row) for row in rows]

    def protection_observations(self):
        """Read stored protection observations."""
        with self.db() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS
                protection_observations (
                    client_id TEXT PRIMARY KEY,
                    evidence TEXT NOT NULL,
                    observed_at TEXT NOT NULL
                )
            """)
            return [
                dict(row) for row in c.execute(
                    "SELECT * FROM protection_observations"
                ).fetchall()
            ]

    def record_protection_observation(
        self, cid, evidence
    ):
        from datetime import datetime, timezone

        if not isinstance(evidence, dict):
            raise ValueError("Invalid evidence")

        self.protection_observations()

        with self.db() as c:
            row = c.execute(
                "SELECT client_id FROM demo_orders "
                "WHERE client_id=?", (cid,)
            ).fetchone()

            if row is None:
                raise ValueError("Unknown order")

            c.execute("""
                INSERT INTO protection_observations
                (client_id, evidence, observed_at)
                VALUES (?, ?, ?)
                ON CONFLICT(client_id) DO UPDATE SET
                evidence=excluded.evidence,
                observed_at=excluded.observed_at
            """, (
                cid,
                json.dumps(evidence, allow_nan=False),
                datetime.now(timezone.utc).isoformat()
            ))

    def filled_entries(self):
        """Return recorded entries with positive fills."""
        with self.db() as c:
            rows = c.execute(
                "SELECT * FROM demo_orders "
                "WHERE acknowledgement IS NOT NULL "
                "ORDER BY ny_date"
            ).fetchall()

            return [
                dict(row) for row in rows
                if json.loads(
                    row['acknowledgement']
                )['filled'] > 0
            ]
