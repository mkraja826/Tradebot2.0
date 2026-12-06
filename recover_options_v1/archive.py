"""Bounded compressed public option research snapshot archive.
No broker operations. Preserve quote provenance; do not certify executable fills.
"""
import argparse
import gzip
import hashlib
import json
import os
import pathlib
import sqlite3
import tempfile
import time
import unittest

MAX_ROWS = 5000
MAX_RAW = 16 * 1024 * 1024
MAX_FILES = 24 * 180
MAX_TOTAL = 1024 * 1024 * 1024
MIN_FREE = 2 * 1024 * 1024 * 1024

def canonical(rows):
    if not rows or len(rows) > MAX_ROWS:
        raise ValueError("snapshot row count")
    if any(not isinstance(r, dict) for r in rows):
        raise ValueError("invalid observation")
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(payload) > MAX_RAW:
        raise ValueError("snapshot too large")
    return payload

def archive(db, dest):
    db, dest = pathlib.Path(db), pathlib.Path(dest)
    dest.mkdir(mode=0o700, parents=True, exist_ok=True)
    with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=5) as conn:
        stamps = [r[0] for r in conn.execute("SELECT DISTINCT received_at FROM option_snapshots ORDER BY received_at")]
        added = 0
        for stamp in stamps:
            if not isinstance(stamp, int) or not 1500000000 <= stamp <= time.time() + 60:
                raise ValueError("invalid timestamp")
            target = dest / f"{stamp}.json.gz"
            if target.exists():
                continue
            rows = [json.loads(r[0]) for r in conn.execute("SELECT payload FROM option_snapshots WHERE received_at=? ORDER BY payload LIMIT ?", (stamp, MAX_ROWS + 1))]
            payload = canonical(rows)
            if any(r.get("received_at") != stamp for r in rows):
                raise ValueError("snapshot time mismatch")
            encoded = gzip.compress(payload, compresslevel=6, mtime=0)
            files = list(dest.glob("*.json.gz"))
            used = sum(p.stat().st_size for p in files)
            stat = os.statvfs(dest)
            if len(files) >= MAX_FILES or used + len(encoded) > MAX_TOTAL or stat.f_bavail * stat.f_frsize < MIN_FREE + len(encoded):
                return {"added": added, "status": "capacity_limit", "execution_enabled": False}
            with tempfile.NamedTemporaryFile(dir=dest, prefix=".snapshot-", delete=False) as temp:
                try:
                    temp.write(encoded)
                    temp.flush()
                    os.fsync(temp.fileno())
                    os.replace(temp.name, target)
                finally:
                    if os.path.exists(temp.name):
                        os.unlink(temp.name)
            added += 1
    return {"added": added, "status": "ok", "execution_enabled": False}

def inventory(dest):
    files = sorted(pathlib.Path(dest).glob("*.json.gz"))
    total = sum(p.stat().st_size for p in files)
    return {"snapshots":len(files), "compressed_bytes":total, "execution_enabled":False,
            "oldest":files[0].name if files else None, "newest":files[-1].name if files else None}

class Tests(unittest.TestCase):
    def test_roundtrip(self):
        data = [{"received_at": 1700000000, "symbol": "C-BTC-1"}]
        self.assertEqual(json.loads(gzip.decompress(gzip.compress(canonical(data)))), data)
    def test_empty(self):
        with self.assertRaises(ValueError): canonical([])
    def test_invalid(self):
        with self.assertRaises(ValueError): canonical([None])
    def test_bound(self):
        with self.assertRaises(ValueError): canonical([{}] * (MAX_ROWS + 1))
    def test_archive(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)
            db=p/"quotes.db"
            with sqlite3.connect(db) as c:
                c.execute("CREATE TABLE option_snapshots(received_at INTEGER,payload TEXT)")
                c.execute("INSERT INTO option_snapshots VALUES (?,?)",(1700000000,json.dumps({"received_at":1700000000,"symbol":"C-BTC-1"})))
            from unittest.mock import patch
            with patch("os.statvfs") as v:
                v.return_value.f_bavail=10**7;v.return_value.f_frsize=4096
                self.assertEqual(archive(db,p/"archive")["added"],1)
                self.assertEqual(archive(db,p/"archive")["added"],0)
            self.assertEqual(inventory(p/"archive")["snapshots"],1)
    def test_time_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d);db=p/"quotes.db"
            with sqlite3.connect(db) as c:
                c.execute("CREATE TABLE option_snapshots(received_at INTEGER,payload TEXT)")
                c.execute("INSERT INTO option_snapshots VALUES (?,?)",(1700000000,json.dumps({"received_at":1700000001})))
            with self.assertRaises(ValueError):archive(db,p/"archive")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--db")
    p.add_argument("--dest")
    args=p.parse_args()
    if args.self_test:
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not args.db or not args.dest:p.error("db and dest required")
    print(json.dumps({"archive":archive(args.db,args.dest),"inventory":inventory(args.dest)}))
