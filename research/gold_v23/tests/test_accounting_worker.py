import unittest, tempfile, threading
from pathlib import Path
from contextlib import closing
from unittest.mock import patch,Mock
from research.gold_v23 import accounting_worker as aw, broker_observation as bo
from research.gold_v23.demo_execution import Journal
from research.gold_v23 import shadow_trading as sh
from research.gold_v23.historical_recovery import QueryBudget
from research.gold_v23.execution_contract import Scope

class WorkerTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.j=Journal(Path(t.name)/"v23-execution-test.sqlite",Scope("12345",777))
        self.now=1000
        with closing(self.j.connect()) as db,db:
            db.execute("INSERT INTO closed VALUES(?,?)",("trade",sh.dumps(dict(entry_id="trade",accounting_backlog=dict(status="pending",attempts=0,next_retry_at=1000)))))
    def worker(self,factory):
        return aw.RecoveryWorker(self.j,factory,clock=lambda:self.now)
    def test_restart_retry(self):
        factory=Mock(side_effect=RuntimeError)
        self.assertEqual(self.worker(factory).step(),"accounting_retry_warning")
        self.j=Journal(self.j.path,self.j.scope)
        self.assertEqual(self.worker(factory).step(),"accounting_idle")
        self.now+=60
        self.assertEqual(self.worker(factory).step(),"accounting_retry_warning")
        self.assertEqual(factory.call_count,2)
    def test_concurrent_claim(self):
        entered=threading.Event();release=threading.Event();results=[]
        def factory():
            entered.set();release.wait(2);raise RuntimeError()
        w=self.worker(factory)
        thread=threading.Thread(target=lambda:results.append(w.step()))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(w.step(),"accounting_worker_busy")
            self.assertEqual(self.worker(Mock()).step(),"accounting_idle")
            self.assertIsNone(self.j.report()["owner"])
        finally:
            release.set();thread.join(3)
        self.assertEqual(results,["accounting_retry_warning"])
    def test_funding_failure_preserves_fill_projection(self):
        w=self.worker(Mock())
        with patch.object(aw,"recover_trade",return_value={"fixture":True}),patch.object(aw,"read_funding",side_effect=TimeoutError),patch.object(self.j,"accounting_enrich",return_value={"status":"accounting_funding_pending"}) as save:
            self.assertEqual(w.step(),"accounting_funding_pending")
            self.assertIsNone(save.call_args.kwargs["funding"])
    def test_stopped_loop(self):
        event=threading.Event();event.set()
        f=Mock();self.worker(f).run(event);f.assert_not_called()

class FundingTests(unittest.TestCase):
    def read(self,rows,meta=None,account=12345,end=200):
        from recover_trading import broker as bm
        from research.gold_v23.execution_contract import EntryReceipt
        scope=Scope("12345",777)
        class Fixture:
            def wallet(self):return {"result":[dict(asset_symbol="USD",asset_id=1,user_id=account)]}
            def _request(self,method,path,**kw):
                assert method=="GET" and path=="/v2/wallet/transactions" and kw["auth"]
                assert kw["params"]["start_time"]==100000000 and kw["params"]["end_time"]==round(end*1000000)
                return dict(result=rows,meta=meta or {})
        receipt=EntryReceipt(scope,"trade",1,True,2,100.,.1,110.)
        with patch.object(bm,"DeltaDemo",Fixture):
            return aw.read_funding(Fixture(),scope,"trade",dict(anchor=100,upper_bound=end,entry_order_id=1),dict(receipt=receipt,last_fill=180.),budget=QueryBudget())
    def row(self,**kw):
        return dict(id=1,created_at="1970-01-01T00:02:00Z",transaction_type="funding",asset_id=1,asset_symbol="USD",product_id=777,amount="0.25") | kw
    def test_fractional_wallet_query(self):
        self.assertEqual(self.read([],end=200.123456).through,200.123456)

    def test_credit(self):self.assertEqual(self.read([self.row()]).paid_usd,-.25)
    def test_empty_as_observed(self):self.assertEqual(self.read([]).paid_usd,0)
    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError,"duplicate_funding_row"):self.read([self.row(),self.row()])
    def test_other_account(self):
        with self.assertRaisesRegex(ValueError,"funding_account_mismatch"):self.read([],account=999)
    def test_late_settlement_ambiguous(self):
        with self.assertRaisesRegex(ValueError,"ambiguous_funding_ownership"):self.read([self.row(created_at="1970-01-01T00:03:10Z")])
    def test_repeat_cursor(self):
        with self.assertRaisesRegex(ValueError,"invalid_funding_cursor"):self.read([],meta={"after":"same"})
