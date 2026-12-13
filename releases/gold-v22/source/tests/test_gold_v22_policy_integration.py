"""Branch-only tests. No broker writes; all journals and policy DBs disposable."""
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from recover_trading.broker import DeltaDemo
from recover_trading.engine import Journal
from recover_trading.gold_v2_episode import EpisodeJournal,client_id
from recover_trading.gold_v2_controller import outstanding
from recover_trading.gold_v2_mark_controller import MarkController
from recover_trading.gold_v2_mark_entry import VERSION,MODEL,MARK_SOURCE
from recover_trading.gold_v22_entry_policy import hold_policy,project_reference,PolicyUnavailable,RETAINED,NEW
from test_gold_v2_mark_entry import envelope
from test_gold_v2_hybrid import NOW

A="mark_trend_pullback"
B="mark_swing_continuation"
C="mark_structure_breakout"
N="mark_volatility_expansion"
X="mark_breakout_retest"

class PolicyIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name); self.path=root/"policy.sqlite"
        self.orders=Journal(root/"orders.sqlite"); self.addCleanup(self.orders.close)
        self.episodes=EpisodeJournal(root/"episodes.sqlite"); self.addCleanup(self.episodes.close)
        self.broker=DeltaDemo()
        with sqlite3.connect(self.path) as db:
            db.executescript("CREATE TABLE policy(id INTEGER PRIMARY KEY,version TEXT,revision INTEGER); CREATE TABLE mode(family TEXT PRIMARY KEY,value TEXT);")
            db.execute("INSERT INTO policy VALUES(1,'gold-v22-policy.1',7)")
            db.executemany("INSERT INTO mode VALUES(?,?)",[(f,"enabled") for f in RETAINED]+[(f,"shadow") for f in NEW])
    def controller(self,path=True):
        return MarkController(self.broker,self.orders,self.episodes,expected_account="123",
            allocation_fraction=.1,enabled=True,clock=lambda:NOW,adaptive_entry=True,
            strategy_policy_path=self.path if path is True else path)
    def reference(self):
        r=envelope()
        row=r["mark_report"]["candidates"][0]
        r["mark_report"]["candidates"]=[dict(row,family=f) for f in (A,B,C,N,X)]
        return r
    def test_filter_and_original_unchanged(self):
        r=self.reference()
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE mode SET value='paused' WHERE family=?",(B,))
        with hold_policy(self.path) as s:
            projected=project_reference(r,s)
        self.assertEqual([c["family"] for c in projected["mark_report"]["candidates"]],[A,C])
        self.assertEqual(len(r["mark_report"]["candidates"]),5)
    def test_missing_database_not_created(self):
        missing=self.path.parent/"missing.sqlite"
        with self.assertRaises(PolicyUnavailable):
            with hold_policy(missing): pass
        self.assertFalse(missing.exists())
    def test_new_strategy_enabled_is_projected(self):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE mode SET value='enabled' WHERE family=?",(N,))
        with hold_policy(self.path) as policy:
            projected=project_reference(self.reference(),policy)
        self.assertIn(N,[r["family"] for r in projected["mark_report"]["candidates"]])
    def test_write_is_serialized(self):
        with hold_policy(self.path):
            with sqlite3.connect(self.path,timeout=.01) as writer:
                with self.assertRaises(sqlite3.OperationalError):
                    writer.execute("UPDATE policy SET revision=8")
        with sqlite3.connect(self.path) as writer:
            writer.execute("UPDATE policy SET revision=8")
        with hold_policy(self.path) as s:
            self.assertEqual(s["revision"],8)
    def test_revision_and_family_durable_before_submission(self):
        c=self.controller(); r=self.reference()
        result={"status":"proposed","version":VERSION,"model_version":MODEL,"signal_source":MARK_SOURCE,
                "entry_family":A,"research_quote_pair":{},"signal_atr":"2.2",
                "proposal":{"side":"buy","size":4,"stop_loss":106.7,"take_profit":116.6}}
        def submit(*args,**kwargs):
            seed=outstanding(self.episodes)[0][1]
            self.assertEqual(seed["signal_provenance"]["entry_family"],A)
            self.assertEqual(seed["signal_provenance"]["strategy_policy_revision"],7)
            with sqlite3.connect(self.path,timeout=.01) as writer:
                with self.assertRaises(sqlite3.OperationalError):
                    writer.execute("UPDATE policy SET revision=8")
            return {"status":"unknown"}
        with patch("recover_trading.gold_v2_mark_controller.verify_account",return_value="123"), patch("recover_trading.gold_v2_mark_controller.prepare_mark",return_value=(result,{"product":{"id":42}})) as prep, patch.object(c.entry,"execute",side_effect=submit):
            self.assertEqual(c.entry_cycle(r)["execution_status"],"unknown")
            self.assertEqual([x["family"] for x in prep.call_args.args[1]["mark_report"]["candidates"]],[A,B,C])
    def test_wrong_prepared_family_no_submission(self):
        c=self.controller()
        result={"status":"proposed","version":VERSION,"model_version":MODEL,"signal_source":MARK_SOURCE,"entry_family":X,"research_quote_pair":{}}
        with patch("recover_trading.gold_v2_mark_controller.verify_account",return_value="123"),patch("recover_trading.gold_v2_mark_controller.prepare_mark",return_value=(result,{})),patch.object(c.entry,"execute") as submit:
            self.assertEqual(c.entry_cycle(self.reference())["status"],"strategy_policy_prepared_family_mismatch")
            submit.assert_not_called()
    def test_missing_policy_does_not_interrupt_management(self):
        c=self.controller(self.path.parent/"missing.sqlite")
        self.episodes.reserve({"symbol":"XAUTUSD","client_id":client_id(3600000),"signal_boundary":3600000,"flat_verified":True,"signal_provenance":{"signal_source":MARK_SOURCE}})
        with patch.object(c,"manage_cycle",return_value={"status":"reconciled"}) as manage,patch.object(c.entry,"execute") as submit:
            self.assertEqual(c.cycle({},[])["status"],"reconciled")
            manage.assert_called_once();submit.assert_not_called()
    def test_missing_policy_blocks_only_entry(self):
        c=self.controller(self.path.parent/"missing.sqlite")
        with patch("recover_trading.gold_v2_mark_controller.verify_account",return_value="123"),patch("recover_trading.gold_v2_mark_controller.prepare_mark") as prep:
            self.assertEqual(c.entry_cycle(self.reference())["status"],"strategy_policy_unavailable")
            prep.assert_not_called()

if __name__=="__main__": unittest.main()
