import unittest
from research.gold_v23.cost_evidence import reconcile,decision

class Costs(unittest.TestCase):
    def test_unknown(self):
        x=reconcile({},.001,{})
        for k in ("cost_vs_decision","fees_and_funding","estimated_total","exit_adverse_difference"):
            self.assertIsNone(x[k])

    def test_short(self):
        r=dict(entry_fee=.1,exit_fees=.2,funding_paid=-.2,side=-1,entry_price=99,
               exit_price=96,exchange_entry_at=4,exchange_exit_at=8,filled=1000)
        refs=dict(entry=dict(reference=100,observed_at=3,estimated_per_unit=1),
                  exit=dict(reference=95,observed_at=6))
        from research.gold_v23.cost_evidence import key
        r.update(entry_id="e",family="test",exit_reason="unclassified_exchange_close",
                 accounting_backlog=dict(reduction_clients=["x"],entry_order_id=1,side=-1,filled=1000),
                 accounting_enrichment=dict(entry_id="e",entry_order_id=1,order_ids=[1,2],
                    fill_ids=["f1","f2"],filled=1000,exit_price=96,exchange_exit_at=8))
        for leg,cid in (("entry","e"),("exit","x")):
            refs[leg].update(entry_key=key("e"),command_key=key(cid),command="close" if leg=="exit" else "entry",
                             attempt_bound=True,family="test",side=-1)
        x=reconcile(r,.001,refs)
        self.assertAlmostEqual(x["fees_and_funding"],.1)
        self.assertAlmostEqual(x["difference_vs_estimate"],1.1)
        refs["entry"]["observed_at"]=5
        self.assertIsNone(reconcile(r,.001,refs)["cost_vs_decision"])

    def test_side(self):
        row=dict(quote=dict(bid=9,ask=10,observed_at=5),selection=dict(side=1))
        self.assertEqual(decision(row,{"dispatch":("x","entry")})["reference"],10)
