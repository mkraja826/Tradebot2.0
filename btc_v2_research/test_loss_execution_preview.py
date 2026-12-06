import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
from btc_v2_research.loss_execution_preview import preview_stop, preview_entry


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.journal=Mock(account="btc")
        self.journal.pending.return_value=[]
        self.journal.state.return_value=dict(entry_intent="owned",initial_risk="1000",direction=1,maximum_size=45)
        orders=[dict(id=i,product_id=84,product_symbol="BTCUSD",client_order_id=None,
                     side="sell",size=45,unfilled_size=45,reduce_only=True,
                     stop_order_type=kind,stop_trigger_method="mark_price",stop_price=price)
                for i,kind,price in ((1,"stop_loss_order","42500"),(2,"take_profit_order","46000"))]
        self.journal.owned_order.side_effect={o["id"]:deepcopy(o) for o in orders}.get
        self.sizing=dict(quantity=45,leverage=20,entry_sizing_verified=True,allocation="0.15")
        self.snapshot=dict(binding=SimpleNamespace(btc_id="btc"),captured_at=995,quote_at=998,
            identity=dict(account_identity_verified=True,parent_membership_verified=True,gold_main_isolation_verified=True),
            positions=[dict(size=45)],orders=orders,mark="43500",
            sizing=self.sizing,sizing_by_allocation={"0.15":self.sizing})

    def stop(self, **proposal):
        return preview_stop(journal=self.journal,snapshot=self.snapshot,recovery={"status":"protected"},
                            proposal=dict(status="shadow_proposal",**proposal),now=1000)

    def test_stop_preview_monotonic_only(self):
        self.assertEqual(self.stop(action="tighten",stop="43000")["fields"],dict(order_id=1,trigger="43000"))
        for price in ("42500","42000","43500","43000.05"):
            self.assertEqual(self.stop(action="tighten",stop=price)["status"],"withheld")

    def test_confirmed_exit_only(self):
        self.assertEqual(self.stop(action="exit",reason="confirmed_loss_invalidation",adverse_count=2)["fields"],
                         dict(side="sell",size=45))
        self.assertEqual(self.stop(action="exit",reason="confirmed_loss_invalidation",adverse_count=1)["status"],"withheld")

    def test_quote_and_owned_trigger_mismatch(self):
        self.snapshot["quote_at"]=980
        self.assertEqual(self.stop(action="tighten",stop="43000")["reason"],"stale_snapshot_or_quote")
        self.snapshot["quote_at"]=998
        self.snapshot["orders"][0]["stop_price"]="42600"
        self.assertEqual(self.stop(action="tighten",stop="43000")["reason"],"protection_lineage_unverified")

    def test_entry_preview_preserves_baseline(self):
        self.snapshot.update(positions=[],orders=[])
        def check(q):
            return preview_entry(journal=self.journal,snapshot=self.snapshot,recovery={"status":"flat"},
                                 proposal=dict(status="shadow_proposal",quantity=q),now=1000)
        self.assertEqual(check(33)["proposed_quantity"],33)
        self.assertTrue(check(33)["requires_executor_change"])
        self.assertEqual(check(46)["status"],"withheld")
        self.assertEqual(self.snapshot["sizing"]["quantity"],45)
        self.assertEqual(check(0)["proposed_quantity"],0)
        self.journal.pending.return_value=["pending"]
        self.assertEqual(check(33)["status"],"withheld")

if __name__=="__main__":
    unittest.main()
