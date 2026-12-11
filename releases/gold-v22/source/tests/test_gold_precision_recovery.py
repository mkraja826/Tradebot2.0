import copy
import json
import sqlite3
import unittest
from test_gold_v2_episode import fixture, NOW
from recover_trading.gold_v2_episode import reconcile, weighted_price_matches
from recover_trading.gold_v2_recovery import replay_precision_rejected, known_brackets
from decimal import Decimal as D
from fractions import Fraction

def evidence():
    seed,r,fills,reductions,snapshot=fixture()
    seed.update(account_id="123",size=3)
    r.update(user_id="123",size=3,average_fill_price="100.666666666666666667")
    fills[1].update(size=2,price=101,new_position={"size":3})
    snapshot["positions"][0].update(user_id="123",size=3,entry_price="100.666666666666666667")
    for leg in snapshot["active_orders"]:
        leg.update(user_id="123",unfilled_size=3)
    return seed,dict(receipt=r,fills=fills,reductions=reductions,snapshot=snapshot,complete=True)

class PrecisionRecoveryTests(unittest.TestCase):
    def test_rounded_split_fill(self):
        seed,e=evidence()
        self.assertEqual(replay_precision_rejected(seed,NOW,e)["status"],"owned_open")
    def test_broker_precision_variants(self):
        for value in ("100.666666666666666667","100.6666666666666666666666667"):
            self.assertTrue(weighted_price_matches(Fraction(302),D(3),D(value)))
    def test_significant_mismatch(self):
        self.assertFalse(weighted_price_matches(Fraction(302),D(3),D("100.676666666666666667")))
    def test_coarse_rounding_rejected(self):
        self.assertFalse(weighted_price_matches(Fraction(302),D(3),D("100.67")))
    def test_missing_or_wrong_evidence(self):
        seed,e=evidence()
        for k,v in (("user_id","456"),("product_id",43),("reduce_only",False),
                    ("stop_trigger_method","last_traded_price"),("stop_price",999)):
            with self.subTest(field=k):
                bad=copy.deepcopy(e);bad["snapshot"]["active_orders"][0][k]=v
                self.assertIsNone(replay_precision_rejected(seed,NOW,bad))
    def test_incomplete_fills(self):
        seed,e=evidence();e["complete"]=False
        self.assertIsNone(replay_precision_rejected(seed,NOW,e))
    def test_read_only_historical_attribution(self):
        seed,e=evidence()
        class Ep:pass
        ep=Ep();ep.db=sqlite3.connect(":memory:")
        try:
            ep.db.execute("CREATE TABLE gold_v2_episode_observations(client_id, observed_at, result, evidence)")
            ep.db.execute("INSERT INTO gold_v2_episode_observations VALUES (?,?,?,?)",
                          (seed["client_id"],NOW,json.dumps({"status":"entry_price_unverified"}),json.dumps(e)))
            before=ep.db.total_changes
            self.assertEqual(set(known_brackets(ep,seed)),{"1","2"})
            self.assertEqual(ep.db.total_changes,before)
        finally:ep.db.close()
