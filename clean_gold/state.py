"""Isolated SQLite research state; no exchange commands or credentials."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
import json

SCHEMA = """
CREATE TABLE IF NOT EXISTS daily_intents (
    ny_date TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL UNIQUE,
    side TEXT NOT NULL CHECK(side IN ('long','short')),
    status TEXT NOT NULL CHECK(status IN ('reserved','observed','closed','unknown')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS position_observations (
    id INTEGER PRIMARY KEY,
    observed_at TEXT NOT NULL,
    intent_id TEXT REFERENCES daily_intents(intent_id),
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL
);
"""

def now():
    return datetime.now(timezone.utc).isoformat()

class State:
    def __init__(self, path):
        self.path = path
        with self.connection() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def reserve_day(self, ny_date, intent_id, side):
        with self.connection() as db:
            cur = db.execute(
                "INSERT INTO daily_intents VALUES (?,?,?,?,?) ON CONFLICT(ny_date) DO NOTHING",
                (ny_date.isoformat(), intent_id, side, "reserved", now()))
            return cur.rowcount == 1

    def day_record(self, ny_date):
        with self.connection() as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM daily_intents WHERE ny_date=?", (ny_date.isoformat(),)).fetchone()
            return dict(row) if row else None

    def observe(self, intent_id, payload):
        with self.connection() as db:
            db.execute("INSERT INTO position_observations(observed_at,intent_id,payload) VALUES (?,?,?)",
                       (now(), intent_id, json.dumps(payload, allow_nan=False)))

    def event(self, kind, payload):
        with self.connection() as db:
            db.execute("INSERT INTO events(created_at,kind,payload) VALUES (?,?,?)",
                       (now(), kind, json.dumps(payload, allow_nan=False)))

    def set_setting(self, key, value):
        with self.connection() as db:
            db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, json.dumps(value, allow_nan=False)))

    def get_setting(self, key, default=None):
        with self.connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default
