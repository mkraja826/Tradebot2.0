"""Reuse M17 memory from attributable operational closes; offline only."""
import unittest
from contextlib import closing
from research.gold_v23 import operational_learning as learning,operational_preview as preview
from research.gold_v23.broker_observation import FundingEvidence
import test_operational_binding as binding

class LearningTests(unittest.TestCase):
    setUp=binding.BindingTests.setUp
    prepare=binding.BindingTests.prepare
    collector_flat=binding.BindingTests.collector_flat
    fill=binding.BindingTests.fill
    leg=binding.BindingTests.leg
    def close_owned(self,known=True):
        cid,p,q=self.prepare();seed,_=preview.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
        preview.capture_protective_ids(self.j,obs.snapshot)
        self.b.receipts[111]=dict(id=111,product_id=777,side="sell",reduce_only=True,state="closed",size=q,unfilled_size=0)
        self.b.fills.append(self.fill("exit",111,"sell",q,p.entry+1,.2,self.b.now+1,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        seed,_=preview.owned_seed(self.j)
        funding=FundingEvidence(self.scope,cid,.01,self.b.now,True,"fixture settlement") if known else None
        obs=self.collector.collect(seed=seed,leverage=20,funding_paid=funding)
        return self.j.observe(obs.snapshot,obs.entry,obs.close,now=self.b.now)
    def test_actual_attributed_close_projects_once_across_restart(self):
        self.assertEqual(self.close_owned()["status"],"closed")
        path=self.root/"v23-learning-operational.sqlite"
        a=learning.sync(self.j,path);self.assertEqual(a["recorded"],1,a);self.assertFalse(a["warnings"])
        b=learning.sync(self.j,path);self.assertEqual(b["recorded"],0,b)
        with closing(self.j.connect()) as db,db:db.execute("DELETE FROM learning_delivery")
        # Simulate a crash after ledger commit but before delivery marker commit.
        c=learning.sync(self.j,path);self.assertEqual(c["recorded"],0,c);self.assertFalse(c["warnings"])
        import sqlite3
        with closing(sqlite3.connect(path)) as db:self.assertEqual(db.execute("SELECT count(*) FROM learning").fetchone()[0],1)
    def test_unknown_settlement_remains_warning_without_fake_learning(self):
        self.assertEqual(self.close_owned(False)["status"],"flat_attribution_unverified")
        out=learning.sync(self.j,self.root/"v23-learning-operational.sqlite")
        self.assertEqual(out["recorded"],0);self.assertEqual(out["warnings"][0]["code"],"learning_evidence_unavailable")
        self.assertIsNone(self.j.report()["owner"])
    def test_foreign_path_is_not_a_migration_target(self):
        with self.assertRaises(ValueError):learning.sync(self.j,self.root/"old-v22.sqlite")

    def test_unattributed_records_do_not_starve_later_genuine_learning(self):
        self.close_owned()
        from research.gold_v23 import shadow_trading as sh
        with closing(self.j.connect()) as db,db:
            cid,raw=db.execute("SELECT entry_id,payload FROM closed").fetchone()
            db.execute("DELETE FROM closed")
            db.execute("INSERT INTO closed VALUES(?,?)",("unknown",sh.dumps(dict(entry_id="unknown",status="flat_attribution_unverified"))))
            db.execute("INSERT INTO closed VALUES(?,?)",(cid,raw))
        path=self.root/"v23-learning-operational.sqlite"
        self.assertEqual(learning.sync(self.j,path,limit=1)["recorded"],0)
        self.assertEqual(learning.sync(self.j,path,limit=1)["recorded"],1)
