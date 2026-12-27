"""Persistent offline simulation ledger. No exchange access."""
import sqlite3
import json
from datetime import datetime
from decimal import Decimal
from contextlib import contextmanager

class SimulationLedger:
    def __init__(self,path):
        self.path=path
        with self.db() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS simulated_orders(
                client_id TEXT PRIMARY KEY, ny_date TEXT NOT NULL,
                side TEXT NOT NULL, size INTEGER NOT NULL, fill TEXT NOT NULL,
                stop TEXT NOT NULL,target TEXT NOT NULL,status TEXT NOT NULL,
                exit_price TEXT,reason TEXT)""")
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_sim_position ON simulated_orders(status) WHERE status='open'")

            c.execute("CREATE TABLE IF NOT EXISTS pending_sim (slot INTEGER PRIMARY KEY CHECK(slot=1), due TEXT NOT NULL, intent TEXT NOT NULL)")
    
    def traded_day(self,day):
        with self.db() as c:
            return c.execute("SELECT 1 FROM simulated_orders WHERE ny_date=?",(day.isoformat(),)).fetchone() is not None

    def pending(self):
        with self.db() as c:
            row=c.execute("SELECT due,intent FROM pending_sim WHERE slot=1").fetchone()
            return (datetime.fromisoformat(row["due"]),json.loads(row["intent"])) if row else None

    def reserve(self,due,intent):
        if due.tzinfo is None or intent.get("status")!="planned" or intent.get("scope")!="demo":
            raise ValueError("Invalid pending intent")
        with self.db() as c:
            if c.execute("SELECT 1 FROM simulated_orders WHERE client_id=? OR status='open'",(intent['client_order_id'],)).fetchone():
                return False
            return c.execute("INSERT OR IGNORE INTO pending_sim VALUES(1,?,?)",(due.isoformat(),json.dumps(intent,default=str))).rowcount==1

    def consume(self,bar_open,fill_price):
        from .simulator import Simulator
        with self.db() as c:
            row=c.execute("SELECT due,intent FROM pending_sim WHERE slot=1").fetchone()
            if row is None:return None
            due=datetime.fromisoformat(row["due"])
            if bar_open<due:return None
            if bar_open>due:
                c.execute("DELETE FROM pending_sim WHERE slot=1")
                return {"status":"expired"}
            intent=json.loads(row["intent"])
            r=Simulator().submit(intent,fill_price)
            c.execute("INSERT INTO simulated_orders VALUES(?,?,?,?,?,?,?,'open',NULL,NULL)",
                      (r["client_order_id"],intent["ny_date"],r["side"],r["size"],
                       str(r["fill_price"]),str(r["stop"]),str(r["target"])))
            c.execute("DELETE FROM pending_sim WHERE slot=1")
            return dict(c.execute("SELECT * FROM simulated_orders WHERE client_id=?",(r["client_order_id"],)).fetchone())

    @contextmanager
    def db(self):
        c=sqlite3.connect(self.path,timeout=5)
        c.row_factory=sqlite3.Row
        try:
            with c:
                c.execute("BEGIN IMMEDIATE")
                yield c
        finally:c.close()

    def open(self,intent,fill_price):
        from .simulator import Simulator
        with self.db() as c:
            row=c.execute("SELECT * FROM simulated_orders WHERE client_id=?",(intent["client_order_id"],)).fetchone()
            if row:return dict(row)
            r=Simulator().submit(intent,fill_price)
            c.execute("INSERT INTO simulated_orders VALUES(?,?,?,?,?,?,?,'open',NULL,NULL)",
                      (r["client_order_id"],intent["ny_date"],r["side"],r["size"],
                       str(r["fill_price"]),str(r["stop"]),str(r["target"])))
            return dict(c.execute("SELECT * FROM simulated_orders WHERE client_id=?",(r["client_order_id"],)).fetchone())

    def active(self):
        with self.db() as c:
            row=c.execute("SELECT * FROM simulated_orders WHERE status='open'").fetchone()
            return dict(row) if row else None

    def observe(self,price):
        p=Decimal(str(price))
        if not p.is_finite() or p<=0:raise ValueError("Invalid price")
        with self.db() as c:
            row=c.execute("SELECT * FROM simulated_orders WHERE status='open'").fetchone()
            if row is None:return None
            stop,target=Decimal(row["stop"]),Decimal(row["target"])
            long=row["side"]=="buy"
            hit_stop=p<=stop if long else p>=stop
            hit_target=p>=target if long else p<=target
            if hit_stop or hit_target:
                c.execute("UPDATE simulated_orders SET status='closed',exit_price=?,reason=? WHERE client_id=?",
                          (str(p if hit_stop else target),"stop" if hit_stop else "target",row["client_id"]))
            return dict(c.execute("SELECT * FROM simulated_orders WHERE client_id=?",(row["client_id"],)).fetchone())
