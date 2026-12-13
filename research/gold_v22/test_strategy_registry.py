import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from strategy_registry import Registry, FAMILIES, NEW, PolicyConflict, PolicyInvalid


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/"policy.sqlite"
        self.registry = Registry(self.path)
        self.registry.initialize()

    def test_defaults_exactly_six(self):
        s = self.registry.snapshot()
        self.assertEqual(s["revision"],0)
        self.assertEqual(s["modes"],dict(FAMILIES))
        self.assertEqual(len(s["modes"]),6)
        self.assertEqual(sum(v=="enabled" for v in s["modes"].values()),3)

    def test_pause_survives_reopen(self):
        self.registry.change("mark_trend_pullback","paused",expected_revision=0,actor="owner-fixture")
        reopened = Registry(self.path)
        self.assertEqual(reopened.initialize()["revision"],1)
        self.assertEqual(reopened.snapshot()["modes"]["mark_trend_pullback"],"paused")
        self.assertEqual(reopened.snapshot()["modes"]["mark_structure_breakout"],"enabled")

    def test_stale_edit_rejected(self):
        self.registry.change("mark_trend_pullback","paused",expected_revision=0,actor="owner-fixture")
        with self.assertRaises(PolicyConflict):
            self.registry.change("mark_structure_breakout","paused",expected_revision=0,actor="owner-fixture")
        self.assertEqual(len(self.registry.history()),1)

    def test_explicit_promotion_persists_and_audits(self):
        for revision,family in enumerate(sorted(NEW)):
            self.registry.change(family,"enabled",expected_revision=revision,actor="owner-fixture")
        reopened=Registry(self.path)
        self.assertEqual(set(reopened.snapshot()["modes"].values()),{"enabled"})
        self.assertEqual(reopened.snapshot()["revision"],3)
        self.assertEqual(len(reopened.history()),3)

    def test_noop_does_not_increment(self):
        self.registry.change("mark_trend_pullback","enabled",expected_revision=0,actor="owner-fixture")
        self.assertEqual(self.registry.snapshot()["revision"],0)
        self.assertEqual(self.registry.history(),[])

    def test_audit(self):
        self.registry.change("mark_trend_pullback","shadow",expected_revision=0,actor="owner-fixture")
        self.assertEqual(self.registry.history()[0][:5],(1,"owner-fixture","mark_trend_pullback","enabled","shadow"))

    def test_invalid_family_mode_actor_revision(self):
        for family,mode,actor,revision in (
            ("mark_rsi_reversal","paused","owner",0),
            ("mark_trend_pullback","invalid","owner",0),
            ("mark_trend_pullback","paused"," ",0),
            ("mark_trend_pullback","paused","owner",True)):
            with self.subTest(family=family,mode=mode), self.assertRaises(PolicyInvalid):
                self.registry.change(family,mode,expected_revision=revision,actor=actor)
        self.assertEqual(self.registry.snapshot()["revision"],0)

    def test_corruption_not_reset(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM mode WHERE family='mark_trend_pullback'")
        db.close()
        with self.assertRaises(PolicyInvalid):
            self.registry.snapshot()
        with self.assertRaises(PolicyInvalid):
            self.registry.initialize()

    def test_concurrent_revision_one_winner(self):
        def edit(family):
            try:
                Registry(self.path).change(family,"paused",expected_revision=0,actor="owner-fixture")
                return "ok"
            except PolicyConflict:
                return "stale"
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(edit, ["mark_trend_pullback","mark_structure_breakout"]))
        self.assertCountEqual(outcomes,["ok","stale"])
        self.assertEqual(len(self.registry.history()),1)

    def test_interrupted_writer_rolls_back_without_resetting_policy(self):
        script="import sqlite3,sys,os; db=sqlite3.connect(sys.argv[1]); db.execute('BEGIN IMMEDIATE'); db.execute(\"UPDATE mode SET value='paused' WHERE family='mark_trend_pullback'\"); db.execute('UPDATE policy SET revision=1'); os._exit(71)"
        result=subprocess.run([sys.executable,'-B','-c',script,str(self.path)],check=False)
        self.assertEqual(result.returncode,71)
        self.assertEqual(self.registry.snapshot()['revision'],0)
        self.assertEqual(self.registry.snapshot()['modes']['mark_trend_pullback'],'enabled')
        self.assertEqual(self.registry.history(),[])


if __name__ == "__main__":
    unittest.main()
