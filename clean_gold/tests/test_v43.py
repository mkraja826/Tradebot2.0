import json,tempfile,unittest
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from clean_gold.v43 import STRATEGY, RISK, build, signal, V43Scanner, V43Scheduler
from clean_gold.v43_protection import BreakEvenManager,fee_break_even,eligible_activation
from clean_gold.indicators import Candle
from clean_gold.normalization import normalize
from clean_gold.runtime_config import RuntimeConfig
from clean_gold.demo_order import bracket_payload
from clean_gold.execution_ledger import ExecutionLedger

T=datetime(2026,12,29,12,tzinfo=timezone.utc)
def snap(**kw):
    args=dict(environment="delta_india_demo",expected_account_id="123",account_id="123",product_id=456,symbol="XAUTUSD",
        equity=10000,available_margin=10000,mark=4000,tick_size=".01",contract_size=".001",lot_step=1,min_lots=1,
        signed_size=0,leverage=20)
    args.update(kw);return normalize(**args)
def config():
    return RuntimeConfig("123",456,"5m","0.05","20","1")
def rows(direction):
    a=[Candle(T-timedelta(hours=4*(79-i)),4002,3998,4000) for i in range(79)]
    a.append(Candle(T,4012,4007,4010) if direction=="buy" else Candle(T,3993,3988,3990))
    return a
class StrategyTests(unittest.TestCase):
    def test_long_and_short(self):
        for side in ("buy","sell"):
            self.assertEqual(signal(rows(side),T)["side"],side)
    def test_no_future_or_partial_signal(self):
        self.assertIsNone(signal(rows("buy"),T-timedelta(minutes=5)))
        r=rows("buy");r.append(Candle(T+timedelta(hours=4),5000,4990,4995))
        self.assertEqual(signal(r,T)["side"],"buy")
    def test_no_breakout(self):
        r=rows("buy");r[-1]=Candle(T,4001,3999,4000)
        self.assertIsNone(signal(r,T))
    def test_risk_target_and_margin(self):
        for side in ("buy","sell"):
            mark=4010 if side=="buy" else 3990
            obs=snap(mark=mark)
            intent=build(obs,signal(rows(side),T),T)
            p,sl,tp=[Decimal(intent[k]) for k in ("reference_price","stop_loss","take_profit")]
            self.assertEqual(abs(tp-p),10*abs(p-sl))
            self.assertLessEqual(intent["sizing"]["estimated_stop_cost"],intent["sizing"]["risk_budget"])
            self.assertEqual(intent["sizing"]["risk_budget"],500)
            self.assertLessEqual(intent["sizing"]["estimated_margin_with_fee_reserve"],9000)
            payload=bracket_payload(intent,obs)
            self.assertEqual(payload["strategy"],STRATEGY)
            self.assertGreater(payload["size"],0)
    def test_fresh_risk_cap(self):
        obs=snap(mark=4010)
        intent=build(obs,signal(rows("buy"),T),T)
        payload=bracket_payload(intent,snap(mark=4010,equity=5000,available_margin=5000))
        self.assertLess(payload["size"],intent["size"])
    def test_only_confirmed_4h_and_no_duplicate(self):
        market,reader,ledger=Mock(),Mock(),Mock()
        scanner=V43Scanner(config(),market,reader,ledger)
        self.assertEqual(scanner.scan(T,T+timedelta(minutes=5))["status"],"waiting_4h_close")
        market.candles.assert_not_called()
        ledger.get.return_value={"client_id":"exists"}
        self.assertEqual(scanner.scan(T-timedelta(minutes=5),T)["status"],"candle_order_exists")
        ledger.get.return_value=None;market.candles.return_value=[]
        self.assertEqual(scanner.scan(T-timedelta(minutes=5),T)["status"],"data_unavailable")
    def test_retry_current_boundary(self):
        scanner=Mock();scanner.scan.side_effect=[{"status":"data_unavailable"},{"status":"planned"}]
        sch=V43Scheduler(scanner,"5m")
        self.assertEqual(sch.tick(T)["status"],"data_unavailable")
        self.assertEqual(sch.tick(T+timedelta(seconds=30))["status"],"planned")
        self.assertEqual(sch.tick(T+timedelta(seconds=45))["status"],"already_scanned")
class BreakEvenTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.ledger=ExecutionLedger(Path(self.tmp.name)/"ledger.db")
        self.reader=Mock();self.market=Mock();self.gate=Mock()
        self.intent=build(snap(mark=4010),signal(rows("buy"),T),T)
        self.payload=bracket_payload(self.intent,snap(mark=4010))
        self.cid=self.payload["client_order_id"];self.q=self.payload["size"]
        self.ledger.reserve(T.astimezone(__import__("zoneinfo").ZoneInfo("America/New_York")).date(),self.payload);self.ledger.claim(self.cid)
        self.ack={"id":111,"product_id":456,"side":"buy","client_order_id":self.cid,"reduce_only":False,"size":self.q,"unfilled_size":0,"state":"closed","average_fill_price":"4010"}
        self.ledger.record(self.cid,self.ack)
        risk=Decimal("4010")-Decimal(self.payload["bracket_stop_loss_price"])
        mark=Decimal("4010")+risk*4
        self.reader.snapshot.return_value=snap(mark=mark,signed_size=self.q)
        self.reader.lookup.return_value=self.ack
        self.reader.complete_fill_observation.return_value=[{"order_id":111,"side":"buy","size":self.q}]
        self.original=self.orders(self.payload["bracket_stop_loss_price"])
        self.lock=fee_break_even("buy",Decimal("4010"),Decimal(".01"))
        self.amended=self.orders(str(self.lock))
        self.reader.complete_order_observation.return_value=self.original
        self.market.candles.return_value=[Candle(T+timedelta(minutes=10),float(mark),4011,4012)]
        self.mgr=BreakEvenManager(self.reader,self.ledger,config(),self.market)
    def tearDown(self):self.tmp.cleanup()
    def orders(self,sl):
        base={"product_id":456,"bracket_order":True,"reduce_only":True,"side":"sell","state":"pending","stop_trigger_method":"mark_price","size":self.q}
        return [dict(base,id=222,stop_order_type="stop_loss_order",stop_price=sl),dict(base,id=333,stop_order_type="take_profit_order",stop_price=self.payload["bracket_take_profit_price"])]
    def call(self,enabled=True):
        return self.mgr.process(T+timedelta(minutes=15),submission_enabled=enabled,entry_gate=self.gate)
    def test_fee_lock_long_and_short(self):
        for side,sgn in [("buy",1),("sell",-1)]:
            e=Decimal("4000");p=fee_break_even(side,e,Decimal(".01"));exit=p*(1-Decimal(sgn)*Decimal(".0001"))
            self.assertGreaterEqual(sgn*(exit-e)-Decimal(".0005")*(e+exit),0)
    def test_preview_does_not_edit(self):
        self.assertEqual(self.call(False)["status"],"v43_break_even_preview")
        self.reader._broker.amend_v43_stop.assert_not_called()
    def test_exact_one_amendment_target_untouched(self):
        self.reader.complete_order_observation.side_effect=[self.original,self.original,self.amended,self.amended]
        self.assertEqual(self.call()["status"],"v43_break_even_locked")
        self.reader._broker.amend_v43_stop.assert_called_once_with(product_id=456,order_id=222,stop_price=self.lock)
        self.assertEqual(self.call()["status"],"v43_break_even_locked")
        self.reader._broker.amend_v43_stop.assert_called_once()
    def test_uncertainty_no_retry(self):
        self.reader._broker.amend_v43_stop.side_effect=TimeoutError()
        self.assertEqual(self.call()["status"],"v43_stop_recovery_pending")
        self.assertEqual(self.call()["status"],"v43_stop_recovery_pending")
        self.reader._broker.amend_v43_stop.assert_called_once()
        self.reader.complete_order_observation.return_value=self.amended
        self.assertEqual(self.call()["status"],"v43_break_even_locked")
        self.reader._broker.amend_v43_stop.assert_called_once()
    def test_foreign_fill_blocks(self):
        self.reader.complete_fill_observation.return_value=[{"order_id":999,"side":"buy","size":self.q}]
        self.assertEqual(self.call()["status"],"v43_position_ownership_unverified")
        self.reader._broker.amend_v43_stop.assert_not_called()
    def test_no_activation_no_edit(self):
        self.market.candles.return_value=[Candle(T+timedelta(minutes=10),4012,4009,4010)]
        self.assertEqual(self.call()["status"],"v43_wait_3r")
        self.reader._broker.amend_v43_stop.assert_not_called()
    def test_price_retraced_before_edit(self):
        self.reader.snapshot.return_value=snap(mark=self.lock-Decimal(".01"),signed_size=self.q)
        self.assertEqual(self.call()["status"],"v43_break_even_wait_price")
        self.reader._broker.amend_v43_stop.assert_not_called()

if __name__=="__main__":unittest.main()
