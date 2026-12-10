"""Offline regression of transient Gold reconciliation failures.

These fixtures exercise the existing append-only episode journal and never
connect to an exchange, submit orders, or change live execution controls.
"""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from recover_trading.gold_v2_episode import EpisodeJournal
from recover_trading.gold_v2_controller import outstanding
from test_gold_v2_episode import fixture, NOW


class GoldRecoveryRetryTests(unittest.TestCase):
    def replay(self, status, mutate, *, closed=False):
        seed, receipt, fills, reductions, snapshot = fixture(closed=closed)
        good = (receipt, fills, reductions, snapshot)
        bad = copy.deepcopy(good)
        complete = mutate(bad)
        with TemporaryDirectory() as folder:
            path = Path(folder) / "episodes.sqlite"
            j = EpisodeJournal(path)
            try:
                cid = j.reserve(seed)
                first = j.record(cid, *bad, now=NOW, complete=complete)
                self.assertEqual(first["status"], status)
                self.assertEqual(len(outstanding(j)), 1)
            finally:
                j.close()

            # The unresolved episode survives restart under the same ID.
            j = EpisodeJournal(path)
            try:
                self.assertEqual(j.reserve(seed), cid)
                self.assertEqual(len(outstanding(j)), 1)
                good[3]["observed"] = NOW + 15
                final = j.record(cid, *good, now=NOW + 15, complete=True)
                self.assertEqual(final["status"], "closed" if closed else "owned_open")
                self.assertEqual(len(outstanding(j)), 0 if closed else 1)
                n = j.db.execute(
                    "SELECT COUNT(*) FROM gold_v2_episode_observations WHERE client_id=?",
                    (cid,),
                ).fetchone()[0]
                self.assertEqual(n, 2)
                self.assertEqual(j.record(cid, *good, now=NOW+15, complete=True), final)
            finally:
                j.close()

    def test_delayed_complete_history(self):
        self.replay("fill_window_incomplete", lambda args: False)

    def test_duplicate_page_then_clean_snapshot(self):
        def duplicate(args):
            args[1].append(copy.deepcopy(args[1][0]))
            return True
        self.replay("duplicate_fill", duplicate)

    def test_conflicting_duplicate_then_clean_snapshot(self):
        def conflict(args):
            bad = copy.deepcopy(args[1][0])
            bad["size"] += 1
            args[1].append(bad)
            return True
        self.replay("duplicate_fill", conflict)

    def test_delayed_protective_receipt_then_verified_close(self):
        def delay(args):
            args[2].clear()
            return True
        self.replay("unattributed_fill", delay, closed=True)

    def test_delayed_position_snapshot(self):
        def delay(args):
            args[3]["positions"][0]["size"] -= 1
            return True
        self.replay("position_mismatch", delay)

    def test_missing_protection_then_valid_observation(self):
        def delay(args):
            args[3]["active_orders"].pop()
            return True
        self.replay("bracket_coverage_unverified", delay)


if __name__ == "__main__":
    unittest.main()
