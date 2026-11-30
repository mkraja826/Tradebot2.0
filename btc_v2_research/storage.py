"""Isolated research storage. No trading database access."""
import json
import sqlite3
import time
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024
RETENTION = 7 * 86400
MAX_RECORD = 65536

class ResearchStore:
    def __init__(self, directory):
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        path = root / "btc_v2_research_snapshots.sqlite3"
        if path.is_symlink():
            raise ValueError("symlink database forbidden")
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=DELETE")
        page_size = self.db.execute("PRAGMA page_size").fetchone()[0]
        self.db.execute("PRAGMA max_page_count=" + str(MAX_BYTES // page_size))
        self.db.execute("CREATE TABLE IF NOT EXISTS research_snapshots (id INTEGER PRIMARY KEY, captured REAL NOT NULL, payload TEXT NOT NULL)")
        self.db.execute("CREATE INDEX IF NOT EXISTS research_captured ON research_snapshots(captured)")
        self.db.commit()

    def append(self, report, now=None):
        now = time.time() if now is None else now
        if report.get("mode") != "public_research_only":
            raise ValueError("research reports only")
        payload = json.dumps(report, allow_nan=False, separators=(",",":"))
        if len(payload.encode()) > MAX_RECORD:
            raise ValueError("snapshot too large")
        with self.db:
            self.db.execute("DELETE FROM research_snapshots WHERE captured < ?", (now-RETENTION,))
        with self.db:
            # A full SQLite file can still reuse freed pages. Evict oldest rows
            # before the ceiling, leaving room for one maximum-size insert.
            page = self.db.execute("PRAGMA page_size").fetchone()[0]
            while True:
                pages = self.db.execute("PRAGMA page_count").fetchone()[0]
                free = self.db.execute("PRAGMA freelist_count").fetchone()[0]
                if (pages-free)*page < MAX_BYTES-4*MAX_RECORD:
                    break
                removed = self.db.execute("DELETE FROM research_snapshots WHERE id IN "
                                          "(SELECT id FROM research_snapshots ORDER BY id LIMIT 128)")
                if not removed.rowcount:
                    break
            self.db.execute("INSERT INTO research_snapshots(captured,payload) VALUES (?,?)",(now,payload))

    def health(self, now=None, window=3600):
        now = time.time() if now is None else now
        counts = {}
        for (payload,) in self.db.execute("SELECT payload FROM research_snapshots WHERE captured BETWEEN ? AND ?",(now-window,now)):
            for row in json.loads(payload)["providers"]:
                item = counts.setdefault(row["provider"],{"observations":0,"schema_valid":0,"recent":0,"failures":0})
                item["observations"] += 1
                item["schema_valid"] += int(row["status"]=="schema_valid")
                item["recent"] += int(row["usable_recent"])
                item["failures"] += int(row["status"]!="schema_valid")
        for item in counts.values():
            item["observed_recent_fraction"] = item["recent"]/item["observations"]
        return counts

    def close(self):
        self.db.close()
