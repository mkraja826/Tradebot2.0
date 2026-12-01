import tempfile,unittest,json
from btc_v2_research.demo_account_binding import Binding
from btc_v2_research.demo_execution_contract import AccountIdentity,DEMO_HOST
from btc_v2_research.demo_gateway import DemoGateway
from btc_v2_research.demo_order_journal import OrderJournal
from btc_v2_research.demo_execution_pipeline import execute_simulated,SimulatedTransport

class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.binding=Binding("11","22","33")
        self.journal=OrderJournal(self.tmp.name,"11")
        self.addCleanup(lambda:self.journal.close())
        self.gateway=DemoGateway(key="fake",secret="fake",binding=self.binding,
            identity=AccountIdentity("11","22","demo"),product_id=27,clock=lambda:123456)
    def execute(self,transport,event="entry-1"):
        return execute_simulated(gateway=self.gateway,journal=self.journal,transport=transport,
            event=event,action="entry",wallet_rows=[{"user_id":11}],fields={"side":"buy","size":2})
    def test_wrong_wallet(self):
        for uid in (22,33,44):
            with self.assertRaises(ValueError):
                self.binding.check_wallet([{"user_id":uid}])
    def test_distinct_accounts(self):
        with self.assertRaises(ValueError):
            Binding("11","11","33")
    def test_timeout_no_retry(self):
        t=SimulatedTransport(TimeoutError())
        self.assertEqual(self.execute(t)["state"],"uncertain")
        self.assertEqual(self.execute(t)["state"],"uncertain")
        self.assertEqual(t.calls,1)
    def test_restart_no_retry(self):
        t=SimulatedTransport(TimeoutError())
        self.execute(t)
        self.journal.close()
        self.journal=OrderJournal(self.tmp.name,"11")
        self.assertEqual(self.execute(t)["state"],"uncertain")
        self.assertEqual(t.calls,1)
    def test_matching_ack(self):
        from btc_v2_research.demo_gateway_journal import prepare_intent
        p=prepare_intent(gateway=self.gateway,journal=self.journal,event="entry-1",
            action="entry",wallet_rows=[{"user_id":11}],fields={"side":"buy","size":2})
        t=SimulatedTransport({"success":True,"result":{"id":1,"product_id":27,
            "client_order_id":p["intent_id"],"state":"open"}})
        self.assertEqual(self.execute(t)["state"],"confirmed")
        self.assertEqual(self.execute(t)["state"],"confirmed")
        self.assertEqual(t.calls,1)
    def test_reduce_only_stop(self):
        req=self.gateway.prepare("protect",wallet_rows=[{"user_id":11}],position_size=2,
            kind="stop",trigger="95",mark="100",tick="0.5",client_order_id="rv3"+"a"*24)
        self.assertTrue(json.loads(req.data)["reduce_only"])
        self.assertEqual(json.loads(req.data)["side"],"sell")
    def test_wrong_trigger(self):
        with self.assertRaises(ValueError):
            self.gateway.prepare("protect",wallet_rows=[{"user_id":11}],position_size=2,
                kind="stop",trigger="105",mark="100",tick="0.5",client_order_id="rv3"+"a"*24)

    def test_atomic_claim_across_connections(self):
        a,_=self.journal.reserve("a",{"symbol":"BTCUSD"})
        b,_=self.journal.reserve("b",{"symbol":"BTCUSD"})
        other=OrderJournal(self.tmp.name,"11")
        try:
            self.assertTrue(self.journal.claim(a))
            self.assertFalse(other.claim(b))
            self.journal.resolve(a,"confirmed")
            self.assertTrue(other.claim(b))
        finally:
            other.close()
    def test_reserved_intents_do_not_deadlock(self):
        self.journal.reserve("other",{"symbol":"BTCUSD"})
        t=SimulatedTransport(TimeoutError())
        self.assertEqual(self.execute(t)["state"],"uncertain")
        self.assertEqual(t.calls,1)
    def test_disabled_http_transport(self):
        from btc_v2_research.demo_http_executor import DemoHTTPExecutor
        with self.assertRaises(PermissionError):
            DemoHTTPExecutor().send(None)

    def test_wallet_commissioning_redacted(self):
        from unittest.mock import patch
        from btc_v2_research.demo_read_commission import commission_wallet
        with patch("btc_v2_research.demo_read_commission.DemoTransport") as transport:
            transport.return_value.get.return_value=[{"user_id":11,"balance":"12345"}]
            report=commission_wallet(key="fake",secret="fake",btc_id="11",parent_id="22",gold_id="33")
            self.assertEqual(report,{"wallet_identity_verified":True,"parent_membership_verified":False,"execution_eligible":False})
            transport.return_value.get.assert_called_once_with("/v2/wallet/balances")
    def test_wallet_commissioning_rejects_foreign(self):
        from unittest.mock import patch
        from btc_v2_research.demo_read_commission import commission_wallet
        with patch("btc_v2_research.demo_read_commission.DemoTransport") as transport:
            for uid in (22,33,44):
                transport.return_value.get.return_value=[{"user_id":uid}]
                report=commission_wallet(key="fake",secret="fake",btc_id="11",parent_id="22",gold_id="33")
                self.assertFalse(report["wallet_identity_verified"])
                self.assertFalse(report["execution_eligible"])

    def test_commissioned_product(self):
        from btc_v2_research.demo_product_commission import verify_product
        row=dict(id=84,symbol="BTCUSD",state="live",trading_status="operational",
                 contract_type="perpetual_futures",contract_value="0.001",tick_size="0.1")
        self.assertEqual(verify_product(row)["product_id"],84)
        self.assertFalse(verify_product(row)["execution_eligible"])
        for field,value in (("id",85),("symbol","XAUTUSD"),("state","expired"),
                            ("trading_status","halted"),("contract_value","0.01"),("tick_size","1")):
            with self.assertRaises(ValueError):
                verify_product(dict(row,**{field:value}))

    def test_commissioned_sizing(self):
        from btc_v2_research.demo_product_commission import propose_quantity
        from btc_v2_research.demo_account_binding import Binding
        row=dict(id=84,symbol="BTCUSD",state="live",trading_status="operational",
                 contract_type="perpetual_futures",contract_value="0.001",tick_size="0.1")
        contract=dict(product_id=84,symbol="BTCUSD",linear=True,contract_unit="BTC",
                      active=True,quote_currency="USD",max_leverage=20,contract_value="0.001",lot_size=1)
        equity=dict(account_id="11",currency="USD",equity="1000",available="200")
        args=dict(row=row,binding=Binding("11","22","33"),wallet_rows=[{"user_id":11}],
                  verified_contract=contract,verified_equity=equity,price="90000")
        result=propose_quantity(**args)
        self.assertEqual(result["quantity"],"44")
        self.assertFalse(result["execution_eligible"])
        for changes in ({"verified_contract":dict(contract,product_id=85)},
                        {"verified_contract":dict(contract,lot_size="0.5")},
                        {"verified_equity":dict(equity,available="199")},
                        {"verified_equity":dict(equity,currency="INR")},
                        {"wallet_rows":[{"user_id":33}]}):
            with self.assertRaises(ValueError):
                propose_quantity(**dict(args,**changes))

    def test_legacy_takeover(self):
        from btc_v2_research.demo_takeover import assess
        p=dict(symbol="BTCUSD",product_id=84,size="5")
        o=dict(symbol="BTCUSD",product_id=84,id=123,reduce_only=True,side="sell",
               kind="stop",trigger_method="mark_price",size="5",trigger="89000")
        args=dict(positions=[p],orders=[o],legacy_stopped=True,identity_verified=True,mark="90000")
        result=assess(**args)
        self.assertTrue(result["takeover_candidate"])
        self.assertFalse(result["execution_eligible"])
        for changes in ({"legacy_stopped":False},{"identity_verified":False},
                        {"orders":[]},{"orders":[dict(o,reduce_only=False)]},
                        {"orders":[dict(o,trigger="91000")]},
                        {"orders":[dict(o,size="4")]},
                        {"positions":[dict(p,product_id=85)]}):
            self.assertFalse(assess(**dict(args,**changes))["takeover_candidate"])
        self.assertTrue(assess(**dict(args,positions=[],orders=[]))["takeover_candidate"])
        self.assertTrue(assess(**dict(args,positions=[dict(p,size="-5")],
                                     orders=[dict(o,side="buy",trigger="91000")]))["takeover_candidate"])

    def test_adaptive_protection(self):
        from btc_v2_research.demo_protection import plan
        args=dict(size=5,entry=90000,mark=91500,stop=89000,target=92000,
                  favorable=91500,atr=500,initial_risk=1000,tick="0.1",aligned=True)
        result=plan(**args)
        self.assertEqual(result["action"],"protect")
        self.assertGreater(float(result["orders"][0]["trigger"]),90000)
        self.assertTrue(all(o["reduce_only"] for o in result["orders"]))
        self.assertEqual(plan(**dict(args,mark=92000))["reason"],"target_crossed")
        self.assertEqual(plan(**dict(args,mark=89000))["reason"],"stop_crossed")
        short=dict(args,size=-5,mark=88500,stop=91000,target=88000,favorable=88500)
        self.assertLess(float(plan(**short)["orders"][0]["trigger"]),90000)
        self.assertEqual(plan(**dict(short,mark=88000))["reason"],"target_crossed")
        with self.assertRaises(ValueError):
            plan(**dict(args,size="1.5"))
        with self.assertRaises(ValueError):
            plan(**dict(args,stop="89000.01"))

    def test_runtime_readiness(self):
        from btc_v2_research.demo_runtime_readiness import ReadinessEvidence, assess
        from dataclasses import replace
        evidence=ReadinessEvidence()
        self.assertFalse(assess(evidence)["commissioning_ready"])
        complete=ReadinessEvidence(**{k:True for k in evidence.__dataclass_fields__})
        self.assertTrue(assess(complete)["commissioning_ready"])
        self.assertFalse(assess(complete)["execution_eligible"])
        for key in evidence.__dataclass_fields__:
            self.assertFalse(assess(replace(complete,**{key:False}))["commissioning_ready"])

    def test_exclusive_worker_lock(self):
        from btc_v2_research.demo_worker_lock import exclusive_worker
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            with exclusive_worker(directory):
                with self.assertRaises(RuntimeError):
                    with exclusive_worker(directory):
                        self.fail("duplicate worker acquired lock")
            with exclusive_worker(directory):
                pass

    def test_authenticated_snapshot_collection(self):
        from unittest.mock import Mock
        from btc_v2_research.demo_snapshot_mapper import collect_snapshot
        from btc_v2_research.demo_account_binding import Binding
        transport=Mock()
        product=dict(id=84,symbol="BTCUSD",state="live",trading_status="operational",
                     contract_type="perpetual_futures",contract_value="0.001",tick_size="0.1")
        transport.get.side_effect=[[{"user_id":11}],[{"product_id":84,"size":"5"}]]
        transport.pages.side_effect=[[product],[dict(id=123,product_id=84,side="sell",
            reduce_only=True,size=5,unfilled_size=5,stop_order_type="stop_loss_order",client_order_id="legacy")]]
        report=collect_snapshot(transport=transport,binding=Binding("11","22","33"))
        self.assertEqual(report["positions"][0]["size"],"5")
        self.assertEqual(report["orders"][0]["kind"],"stop")
        self.assertFalse(report["execution_eligible"])
        self.assertFalse(report["wallet"]["parent_membership_verified"])
        transport.reset_mock()
        transport.get.side_effect=[[{"user_id":33}]]
        with self.assertRaises(ValueError):
            collect_snapshot(transport=transport,binding=Binding("11","22","33"))
        transport.pages.assert_not_called()

if __name__=="__main__":
    unittest.main()
