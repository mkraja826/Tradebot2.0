import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from recover_trading.gold_v2_trade_epoch import project_trade_epoch, read_trade_epoch


def row(boundary, status, *, account="123", anchor=None):
    cid = "episode-" + str(boundary)
    seed = {"client_id": cid, "symbol": "XAUTUSD", "account_id": account,
            "flat_verified": True, "signal_boundary": boundary,
            "flat_observed_at": boundary if anchor is None else anchor}
    result = {"symbol": "XAUTUSD", "execution_effect": "none", "status": status}
    if status == "closed":
        result.update(size=0, fill_ids=["entry", "exit"])
    elif status == "owned_open":
        result.update(size=2, initial_filled_size=2, client_id=cid, fill_ids=["entry"])
    elif status == "terminal_no_fill":
        result.update(size=0, fill_ids=[])
    return cid, json.dumps(seed), None if status is None else json.dumps(result)


class TradeEpochTests(unittest.TestCase):
    def project(self, rows):
        return project_trade_epoch(rows, start_utc=900, account_id="123")

    def test_restart_numbering_preserves_history(self):
        out = self.project([row(300, "closed"), row(600, "unattributed_fill"),
                            row(900, "terminal_no_fill"), row(1200, "closed"),
                            row(1500, "owned_open")])
        self.assertEqual(out["historical_episode_count"], 2)
        self.assertEqual(out["historical_unresolved_count"], 1)
        self.assertEqual([e["trade_number"] for e in out["episodes"]], [None, 1, 2])
        self.assertFalse(out["trading_authorized"])
        self.assertEqual(out["execution_effect"], "none")

    def test_empty_epoch_does_not_invent_trade(self):
        out = self.project([row(300, "closed")])
        self.assertEqual(out["numbered_trade_count"], 0)
        self.assertEqual(out["episodes"], [])

    def test_unresolved_current_episode_prevents_later_numbering(self):
        out = self.project([row(900, "closed"), row(1200, None), row(1500, "closed")])
        self.assertEqual([e["trade_number"] for e in out["episodes"]], [1, None, None])
        self.assertFalse(out["numbering_complete"])
        self.assertEqual(out["current_unresolved_outcome_count"], 1)

    def test_reconciled_no_submission_does_not_consume_number(self):
        out = self.project([row(900, "terminal_no_submission"), row(1200, "closed")])
        self.assertEqual([e["trade_number"] for e in out["episodes"]], [None, 1])

    def test_stable_order_and_exact_cutoff(self):
        rows = [row(1200, "closed"), row(600, "closed", anchor=900), row(300, "closed")]
        self.assertEqual(self.project(rows), self.project(list(reversed(rows))))
        self.assertEqual([e["trade_number"] for e in self.project(rows)["episodes"]], [1, 2])

    def test_fractional_runtime_anchor(self):
        out = self.project([row(600, "closed", anchor=899.75),
                            row(900, "closed", anchor=900.25)])
        self.assertEqual(out["historical_episode_count"], 1)
        self.assertEqual(out["episodes"][0]["anchor_utc"], 900.25)
        self.assertEqual(out["episodes"][0]["trade_number"], 1)

    def test_invalid_fractional_anchor(self):
        for anchor in (float("nan"), float("inf"), True, "900.25"):
            with self.subTest(anchor=anchor):
                with self.assertRaises(ValueError):
                    self.project([row(900, "closed", anchor=anchor)])

    def test_wrong_account_or_duplicate_rejected(self):
        with self.assertRaises(ValueError):
            self.project([row(900, "closed", account="456")])
        with self.assertRaises(ValueError):
            self.project([row(900, "closed"), row(900, "closed")])

    def test_malformed_fill_evidence_never_gets_number(self):
        cid, seed, raw = row(900, "closed")
        result = json.loads(raw)
        result["fill_ids"] = ["same", "same"]
        out = self.project([(cid, seed, json.dumps(result)), row(1200, "closed")])
        self.assertEqual(out["episodes"][0]["journal_status"], "fill_evidence_unverified")
        self.assertEqual(out["numbered_trade_count"], 0)

    def test_snapshot_read_only_and_latest_observation(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "snapshot.sqlite"
            cid, seed, raw = row(900, "closed")
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""
                    CREATE TABLE gold_v2_episodes(client_id TEXT PRIMARY KEY, seed TEXT);
                    CREATE TABLE gold_v2_episode_observations(
                        client_id TEXT, observed_at INTEGER, result TEXT,
                        PRIMARY KEY(client_id, observed_at));
                """)
                db.execute("INSERT INTO gold_v2_episodes VALUES (?,?)", (cid, seed))
                db.execute("INSERT INTO gold_v2_episode_observations VALUES (?,?,?)",
                           (cid, 901, row(900, "unattributed_fill")[2]))
                db.execute("INSERT INTO gold_v2_episode_observations VALUES (?,?,?)",
                           (cid, 902, raw))
                db.commit()
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            out = read_trade_epoch(path, start_utc=900, account_id="123")
            self.assertEqual(out["episodes"][0]["trade_number"], 1)
            self.assertEqual(before, hashlib.sha256(path.read_bytes()).hexdigest())
            with self.assertRaises(FileNotFoundError):
                read_trade_epoch(Path(folder) / "missing.sqlite",
                                 start_utc=900, account_id="123")


if __name__ == "__main__":
    unittest.main()
