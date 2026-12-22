"""Offline acknowledgement contract regression tests."""
import unittest
from decimal import Decimal
from clean_gold.acknowledgement import acknowledge,resolve_duplicate

class AcknowledgementTests(unittest.TestCase):
    def payload(self):
        return dict(product_id=456,side="buy",client_order_id="cg-20261221",reduce_only=False,size=4)
    def row(self,**changes):
        r=dict(self.payload(),id=789,state="closed",unfilled_size=0,average_fill_price="2000.25")
        r.update(changes);return r
    def test_full(self):
        r=acknowledge(self.payload(),self.row())
        self.assertEqual(r.filled,4)
        self.assertEqual(r.average_fill,Decimal("2000.25"))
    def test_partial(self):
        r=acknowledge(self.payload(),self.row(state="open",unfilled_size=2))
        self.assertEqual((r.filled,r.remaining),(2,2))
    def test_pending(self):
        r=acknowledge(self.payload(),self.row(state="pending",unfilled_size=4,average_fill_price=None))
        self.assertIsNone(r.average_fill)
    def test_cancelled_partial(self):
        r=acknowledge(self.payload(),self.row(state="cancelled",unfilled_size=3))
        self.assertEqual(r.filled,1)
    def test_duplicate(self):
        self.assertEqual(resolve_duplicate(self.payload(),self.row()),acknowledge(self.payload(),self.row()))
    def test_wrong_identity(self):
        for change in (dict(product_id=999),dict(side="sell"),dict(client_order_id="other"),dict(reduce_only=True)):
            with self.assertRaises(ValueError):acknowledge(self.payload(),self.row(**change))
    def test_invalid_quantity(self):
        for left in (-1,5,"1.5",1):
            with self.assertRaises(ValueError):acknowledge(self.payload(),self.row(unfilled_size=left))
    def test_invalid_fill(self):
        for price in ("NaN","0","-1"):
            with self.assertRaises(ValueError):acknowledge(self.payload(),self.row(average_fill_price=price))
