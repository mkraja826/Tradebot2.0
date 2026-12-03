"""Synthetic historical acknowledgement recovery; no live exchange calls."""
import copy
import unittest
from btc_v2_research import test_demo_engine as fixture


class HistoricalEntryRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.EngineTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.venue.mode="timeout_after"
        self.assertEqual(self.f.entry()["status"],"uncertain")
        self.f.venue.mode=None
        self.order=next(iter(self.f.venue.orders.values()))
        self.order["created_at"]=fixture.NOW*1_000_000
        self.orders=[copy.deepcopy(self.order)]
        self.fills=[dict(id="synthetic-fill",order_id=str(self.order["id"]),
            product_id=84,product_symbol="BTCUSD",side=self.order["side"],
            size=str(self.order["size"]),price="60000",commission=".01",
            settling_asset_symbol="USD",created_at=fixture.NOW*1_000_000)]
        original_get=self.f.venue.get
        original_pages=self.f.venue.pages
        def get(path,params=None,*,envelope=False):
            if path.startswith("/v2/orders/client_order_id/"):
                raise LookupError("synthetic client lookup unavailable")
            return original_get(path,params,envelope=envelope)
        def pages(path,params):
            if path=="/v2/orders/history":return copy.deepcopy(self.orders)
            if path=="/v2/fills":return copy.deepcopy(self.fills)
            return original_pages(path,params)
        self.f.venue.get=get;self.f.venue.pages=pages
        self.f.now+=20

    def test_positive_history_acknowledgement_never_resends(self):
        self.f.engine.reconcile(self.f.snapshot())
        self.assertFalse(self.f.journal.pending())
        self.assertEqual(len(self.f.venue.calls),1)
        self.assertTrue(self.f.journal.state("position")["position_seen"])
        self.assertIsNotNone(self.f.journal.owned_order(self.order["id"]))

    def test_incomplete_fill_evidence_preserves_uncertain_state(self):
        self.fills=[]
        self.f.engine.reconcile(self.f.snapshot())
        self.assertEqual(self.f.journal.pending()[0][3],"uncertain")
        self.assertIsNone(self.f.journal.state("position"))
        self.assertEqual(len(self.f.venue.calls),1)

    def test_foreign_history_preserves_uncertain_state(self):
        self.orders[0]["user_id"]="foreign"
        self.f.engine.reconcile(self.f.snapshot())
        self.assertTrue(self.f.journal.pending())
        self.assertEqual(len(self.f.venue.calls),1)

    def test_duplicate_history_preserves_uncertain_state(self):
        self.orders.append(copy.deepcopy(self.orders[0]))
        self.f.engine.reconcile(self.f.snapshot())
        self.assertTrue(self.f.journal.pending())
        self.assertEqual(len(self.f.venue.calls),1)

    def test_mismatched_numeric_order_preserves_uncertain_state(self):
        self.order["bracket_stop_loss_price"]="58000"
        self.f.engine.reconcile(self.f.snapshot())
        self.assertTrue(self.f.journal.pending())
        self.assertEqual(len(self.f.venue.calls),1)
