import unittest,tempfile
from pathlib import Path
from types import SimpleNamespace
from research.gold_v23.cost_evidence import key,reconcile,decision
from research.gold_v23.decision_evidence import Store,Observer

class Receipts(unittest.TestCase):
    def setUp(self):
        self.r=dict(family="f",entry_id="e",side=1,filled=2,entry_fee=.1,exit_fees=.15,
            exchange_entry_at=4.1,exchange_exit_at=6.2,entry_price=94,exit_price=85,exit_reason="unclassified_exchange_close",
            accounting_backlog=dict(side=1,filled=2,reduction_clients=["x"],entry_order_id=11,protective_ids=[22]),
            accounting_enrichment=dict(entry_id="e",filled=2,entry_order_id=11,order_ids=[11,33],
                fill_ids=["a","b","c"],exit_price=85,exchange_exit_at=6.2))
        self.ref=dict(exit=dict(command_key=key("x"),entry_key=key("e"),attempt_bound=True,
            side=1,family="f",command="close",reference=95,observed_at=5))
    def test_failed_transport(self):
        with tempfile.TemporaryDirectory() as td:
            s=Store(Path(td)/"private"/"db",reserve=0)
            obs=Observer(s)
            ctx=dict(dispatch=("x","close"),owner=dict(entry_id="e",plan=SimpleNamespace(side=1,family="f")),
                receipt=dict(transport_attempted=False,status="broker_preflight_failed"))
            obs.process((dict(quote=dict(observed_at=5,bid=95,ask=96),observed_at=5,status="broker_preflight_failed"),ctx))
            self.assertEqual(obs.written,1)
            self.assertEqual(s.references(key("e")),{})
            self.assertIsNone(reconcile(dict(self.r,exit_reason="sl"),.001,self.ref)["exit_reference"])

    def test_linked_partial_prints(self):
        d=reconcile(self.r,.001,self.ref)
        self.assertEqual(d["exit_adverse_difference"],10)
        self.assertAlmostEqual(d["exit_decision_to_fill_seconds"],1.2)
        self.assertEqual(d["round_trip_commission"],.25)
        self.assertIsNone(d["fees_and_funding"])
        self.assertIsNone(d["estimated_total"])

    def test_disjoint(self):
        for k,v in [("entry_id","z"),("family","g"),("side",-1),("filled",1),("exit_reason","take_profit")]:
            self.assertIsNone(reconcile(dict(self.r,**{k:v}),1,self.ref)["exit_reference"])
        for k,v in [("command_key",key("other")),("entry_key",key("other")),("attempt_bound",False)]:
            self.assertIsNone(reconcile(self.r,1,dict(exit=dict(self.ref["exit"],**{k:v})))["exit_reference"])
        for ids in [[11,22],[11,33,44],[33,44]]:
            self.r["accounting_enrichment"]["order_ids"]=ids
            self.assertIsNone(reconcile(self.r,1,self.ref)["exit_reference"])
