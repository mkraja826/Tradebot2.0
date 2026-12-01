import copy
import unittest
from btc_v2_research.demo_legacy_risk import establish


class RiskEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.order=dict(id=1,product_id=84,client_order_id="legacy",state="closed",reduce_only=False,
                        unfilled_size=0,side="sell",size=33,average_fill_price="59327",bracket_stop_loss_price="59963.3",
                        created_at="2026-11-30T09:48:34.213531Z")
        self.fills=[dict(id="fill",order_id="1",product_id=84,side="sell",size="33",price="59327")]
        self.position=dict(product_id=84,size=-33,entry="59327")
        self.stop=dict(product_id=84,reduce_only=True,side="buy",unfilled_size=33,
                       stop_trigger_method="mark_price",stop_order_type="stop_loss_order",stop_price="59963.3")

    def proof(self):
        return establish(order=self.order,fills=self.fills,position=self.position,
                         protection=[self.stop],client_id="legacy",account="11",reserved_stop="59963.3",reserved_created=1796032113)

    def test_exact_broker_entry_and_linked_fills_establish_original_risk(self):
        result=self.proof();self.assertEqual(result["initial_risk"],"636.3")
        self.assertEqual(result["quantity"],33);self.assertNotIn("legacy",str(result))

    def test_current_stop_or_unrelated_fill_never_invents_risk(self):
        for obj,key,value in [(self.order,"bracket_stop_loss_price",None),(self.fills[0],"order_id","2"),
                              (self.fills[0],"size","32"),(self.fills[0],"user_id","22"),
                              (self.position,"entry","59328"),(self.stop,"stop_price","60000"),
                              (self.order,"client_order_id","other")]:
            old=obj.get(key);obj[key]=value
            with self.subTest(key=key),self.assertRaises((ValueError,TypeError,ArithmeticError)):self.proof()
            if old is None:obj.pop(key,None)
            else:obj[key]=old

    def test_duplicate_fills_rejected(self):
        self.fills.append(copy.deepcopy(self.fills[0]))
        with self.assertRaises(ValueError):self.proof()
