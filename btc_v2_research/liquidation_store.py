"""Persist observed liquidation summaries, not trading records."""
import json
import sqlite3
import time
import shutil
from pathlib import Path

class LiquidationStore:
    def __init__(self,directory):
        root=Path(directory)
        root.mkdir(parents=True,exist_ok=True)
        self.root=root
        path=root/"btc_v2_liquidations.sqlite3"
        if path.is_symlink():
            raise ValueError("symlink database forbidden")
        self.db=sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=DELETE")
        page=self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute("PRAGMA max_page_count="+str(32*1024*1024//page))
        self.db.execute("CREATE TABLE IF NOT EXISTS summaries (captured REAL PRIMARY KEY,payload TEXT NOT NULL)")
        self.db.commit()
        self.last=None
    def append(self,report,now=None):
        now=time.time() if now is None else now
        if self.last is not None and now-self.last<15:
            return False
        if shutil.disk_usage(self.root).free<512*1024*1024:
            return False
        if report.get("status")!="message_received":
            return False
        payload=json.dumps(report,allow_nan=False,separators=(",",":"))
        if len(payload.encode())>32768:
            raise ValueError("summary too large")
        with self.db:
            self.db.execute("DELETE FROM summaries WHERE captured < ?",(now-3*86400,))
        with self.db:
            self.db.execute("INSERT INTO summaries VALUES (?,?)",(now,payload))
        self.last=now
        return True
    def close(self):
        self.db.close()
