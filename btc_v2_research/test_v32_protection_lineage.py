import unittest
from unittest.mock import Mock
from copy import deepcopy
from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection

class ProtectionLineageTests(unittest.TestCase):
    def setUp(self):
        orders=[dict(id=i,product_id=84,product_symbol="BTCUSD",client_order_id=None,
                     side="sell",size=45,unfilled_size=45,reduce_only=True,
                     stop_order_type=kind,stop_trigger_method="mark_price",stop_price=price)
                for i,kind,price in ((1,"stop_loss_order","42500"),(2,"take_profit_order","46000"))]
        self.snapshot=dict(positions=[{"size":45}],orders=orders,identity={
            "account_identity_verified":True,"parent_membership_verified":True,
            "gold_main_isolation_verified":True})
        self.journal=Mock()
        self.journal.pending.return_value=[]
        self.owned={o["id"]:deepcopy(o) for o in orders}
        self.journal.owned_order.side_effect=self.owned.get
        self.recovery={"status":"protected"}

    def verify(self):
        return verified_shadow_protection(self.journal,self.snapshot,self.recovery)

    def test_acknowledged_bracket(self):
        self.assertTrue(self.verify())
        self.snapshot["orders"][0]["stop_price"]="42500.00"
        self.assertTrue(self.verify())

    def test_external_stop_and_target_changes_withheld(self):
        for i,price in ((0,"43000"),(0,"42000"),(1,"45500")):
            with self.subTest(i=i,price=price):
                original=self.snapshot["orders"][i]["stop_price"]
                self.snapshot["orders"][i]["stop_price"]=price
                self.assertFalse(self.verify())
                self.snapshot["orders"][i]["stop_price"]=original

    def test_unknown_order_or_pending_intent(self):
        self.journal.pending.return_value=["pending"]
        self.assertFalse(self.verify())
        self.journal.pending.return_value=[]
        self.owned.pop(1)
        self.assertFalse(self.verify())

    def test_unverified_identity_and_recovery(self):
        self.snapshot["identity"]["gold_main_isolation_verified"]=False
        self.assertFalse(self.verify())
        self.snapshot["identity"]["gold_main_isolation_verified"]=True
        self.recovery["status"]="repair_required"
        self.assertFalse(self.verify())

if __name__=="__main__":
    unittest.main()
