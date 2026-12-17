"""Sanitized offline reconstruction of the 2026-12-16 demo trade.

Synthetic account/order/fill identifiers; observed quantities, prices, fees,
timestamps and nested position chain. Not a capture of the failure-time payload.
"""
import unittest
from copy import deepcopy
from dataclasses import replace
from research.gold_v23 import broker_observation as bo
from research.gold_v23.execution_contract import Scope

class ObservedPartialFill(unittest.TestCase):
    def setUp(self):
        self.scope=Scope("12345",777)
        self.seed=bo.Seed("entry-fixture",1797377110,-1,4221,3682.66,3673.19)
        self.now=1797381194
        self.entry=dict(id=101,product_id=777,user_id=12345,client_order_id="entry-fixture",
            side="sell",reduce_only=False,state="closed",size=4221,unfilled_size=0,
            average_fill_price="3680.925242833451788675669273",
            bracket_stop_loss_price="3682.66",bracket_take_profit_price="3673.19",
            created_at="2026-12-15T23:25:12.153045Z")
        self.exit=dict(id=102,product_id=777,user_id=12345,product_symbol="XAUTUSD",
            side="buy",reduce_only=True,state="closed",size=4221,unfilled_size=0,
            stop_order_type="stop_loss_order",stop_trigger_method="mark_price",
            stop_price="3682.66",bracket_order=True,margin_mode="isolated",
            created_at="2026-12-15T23:25:12.288103Z",
            meta_data=dict(parent_type="position",parent_id="12345_XAUTUSD",
                entry_price=self.entry["average_fill_price"]))
        def fill(fid,oid,side,size,price,fee,t,pos):
            return dict(id=fid,order_id=str(oid),product_id=777,side=side,
                size=str(size),price=price,commission=fee,created_at=t,
                settling_asset_symbol="USD",meta_data={"new_position":{"size":pos}})
        self.fills=[
            fill("f3",102,"buy",4221,"3682.77","1.65087605","2026-12-15T23:29:39.199589Z",0),
            fill("f2",101,"sell",1004,"3680.91","0.3924763","2026-12-15T23:25:12.293850Z",-4221),
            fill("f1",101,"sell",3217,"3680.93","1.25757282","2026-12-15T23:25:12.293806Z",-3217)]
    def receipt(self):
        return bo.terminal_entry_receipt(self.scope,self.seed,self.entry,self.fills,now=self.now)
    def replay(self):
        return bo.replay(self.scope,replace(self.seed,protective_ids=(102,)),self.entry,[self.exit],self.fills,now=self.now)
    def test_observed_partial_fill_and_stop(self):
        r=self.receipt()
        self.assertEqual(r.filled,4221)
        self.assertEqual(bo.recover_protective_order(self.scope,self.seed,self.entry,self.exit,r),102)
        x=self.replay()
        self.assertEqual((x["signed_size"],x["exited"]),(0,4221))
        self.assertAlmostEqual(x["average_exit"],3682.77)
        self.assertAlmostEqual(x["exit_fee"],1.65087605)
    def test_wrong_protective_parent_rejected(self):
        self.exit["meta_data"]["parent_id"]="other"
        with self.assertRaisesRegex(ValueError,"unattributed_fill"):
            bo.recover_protective_order(self.scope,self.seed,self.entry,self.exit,self.receipt())
    def test_missing_position_evidence_diagnostic(self):
        del self.fills[1]["meta_data"]["new_position"]
        try:self.replay()
        except KeyError as e:
            self.assertEqual(bo.missing_field_diagnostic(e),dict(missing_field="new_position",observation_stage="fill_position_size"))
        else:self.fail("missing position evidence accepted")
    def test_null_position_metadata_rejected(self):
        self.fills[1]["meta_data"]["new_position"]=None
        with self.assertRaisesRegex(ValueError,"invalid_fill_position_metadata"):self.replay()
    def test_wrong_position_chain_rejected(self):
        self.fills[1]["meta_data"]["new_position"]["size"]=-1
        with self.assertRaisesRegex(ValueError,"fill_chain_mismatch"):self.replay()
    def test_duplicate_fill_rejected(self):
        self.fills.append(deepcopy(self.fills[-1]))
        with self.assertRaisesRegex(ValueError,"duplicate_or_invalid_fill"):self.receipt()


class HistoricalRecoveryTests(ObservedPartialFill):
    def recover(self, mutate=None, **kwargs):
        from unittest.mock import patch
        from recover_trading import broker as broker_module
        from research.gold_v23.historical_recovery import recover_trade
        outer=self
        class Fixture:
            def wallet(self):return {"result":[{"asset_symbol":"USD","user_id":12345}]}
            def fills_page(self,pid,cursor,**kw):
                outer.assertEqual(kw,dict(start_time_us=outer.seed.anchor*1000000,end_time_us=int(bo.dec(backlog["upper_bound"])*1000000)))
                return dict(result=outer.fills,meta={})
        b=Fixture()
        backlog=dict(status="pending",anchor=self.seed.anchor,upper_bound=self.now,
            side=-1,contracts=4221,stop=3682.66,target=3673.19,protective_ids=(),
            reduction_clients=(),entry_order_id=101,filled=4221,
            entry_price=float(self.entry["average_fill_price"]),entry_fee=1.65004912)
        if mutate:mutate(backlog)
        def lookup(broker,scope,**kw):
            return self.entry if "client_id" in kw else self.exit
        with patch.object(broker_module,"DeltaDemo",Fixture),patch.object(bo,"lookup_order",side_effect=lookup):
            return recover_trade(b,self.scope,self.seed.client_id,backlog,**kwargs)
    def test_fractional_exit_window(self):
        end=bo.stamp("2026-12-15T23:29:39.199590Z")
        r=self.recover(lambda b:b.update(upper_bound=end))
        self.assertEqual(r["exited"],4221)
        with self.assertRaisesRegex(ValueError,"fill_outside_accounting_window"):
            self.recover(lambda b:b.update(upper_bound=int(end)))
    def test_historical_recovery(self):
        x=self.recover()
        self.assertEqual(x["exited"],4221)
        self.assertEqual(x["signed_size"],0)
    def test_wrong_entry_identity(self):
        with self.assertRaisesRegex(ValueError,"accounting_entry_mismatch"):
            self.recover(lambda b:b.update(entry_order_id=999))
    def test_wrong_exit_account(self):
        self.exit["user_id"]=999
        with self.assertRaisesRegex(ValueError,"wrong_order_account"):self.recover()
    def test_later_trade_rejected(self):
        self.fills[0]["created_at"]="2026-12-16T02:00:00Z"
        with self.assertRaisesRegex(ValueError,"fill_outside_accounting_window"):self.recover()
    def test_missing_exit_rejected(self):
        self.fills.pop(0)
        with self.assertRaisesRegex(ValueError,"historical_close_incomplete"):self.recover()


    def test_order_outside_window_rejected(self):
        self.exit["created_at"]="2026-12-16T02:00:00Z"
        with self.assertRaisesRegex(ValueError,"order_outside_accounting_window"):self.recover()

    def test_recovery_budget_exhausted(self):
        from research.gold_v23.historical_recovery import QueryBudget
        with self.assertRaisesRegex(ValueError,"historical_request_budget_exhausted"):
            self.recover(budget=QueryBudget(max_requests=1))

    def test_wrong_product_order_rejected(self):
        self.exit["product_id"]=999
        with self.assertRaisesRegex(ValueError,"wrong_order_product"):self.recover()
    def test_wrong_client_rejected(self):
        self.entry["client_order_id"]="another-entry"
        with self.assertRaisesRegex(ValueError,"wrong_order_client_id"):self.recover()
    def test_wrong_numeric_order_rejected(self):
        self.exit["id"]=103
        with self.assertRaisesRegex(ValueError,"wrong_order_id"):self.recover()
    def test_wrong_fill_symbol_rejected(self):
        self.fills[0]["product_symbol"]="BTCUSD"
        with self.assertRaisesRegex(ValueError,"wrong_product_row"):self.recover()
    def test_foreign_fill_account_rejected(self):
        self.fills[0]["user_id"]=999
        with self.assertRaisesRegex(ValueError,"wrong_order_account"):self.recover()
    def test_duplicate_lineage_rejected(self):
        with self.assertRaisesRegex(ValueError,"invalid_accounting_lineage"):
            self.recover(lambda b:b.update(protective_ids=(102,102)))
    def test_unrelated_order_rejected(self):
        self.fills[0]["order_id"]="103"
        with self.assertRaisesRegex(ValueError,"wrong_order_id"):self.recover()
    def test_identity_returned(self):
        r=self.recover()
        self.assertEqual(r["fill_ids"],("f1","f2","f3"))
        self.assertEqual(r["order_ids"],(101,102))

class HistoricalBudgetTests(unittest.TestCase):
    def test_counts_fallback_requests(self):
        from research.gold_v23.historical_recovery import QueryBudget,BoundedReader
        from unittest.mock import Mock
        b=Mock()
        r=BoundedReader(b,QueryBudget(max_requests=2))
        r._request("GET","/v2/orders/history",auth=True)
        r._request("GET","/v2/orders/history",auth=True)
        with self.assertRaisesRegex(ValueError,"historical_request_budget_exhausted"):
            r._request("GET","/v2/orders/history",auth=True)
        self.assertEqual(b._request.call_count,2)

    def test_timeout_no_retry(self):
        from research.gold_v23.historical_recovery import QueryBudget
        from unittest.mock import Mock
        f=Mock(side_effect=TimeoutError)
        with self.assertRaisesRegex(ValueError,"historical_request_timeout"):QueryBudget().call(f)
        f.assert_called_once()

    def test_deadline_before_request(self):
        from research.gold_v23.historical_recovery import QueryBudget
        from unittest.mock import Mock
        clock=iter([0,31]).__next__
        f=Mock()
        with self.assertRaisesRegex(ValueError,"historical_deadline_exceeded"):
            QueryBudget(clock=clock).call(f)
        f.assert_not_called()

    def test_deadline_after_request(self):
        from research.gold_v23.historical_recovery import QueryBudget
        from unittest.mock import Mock
        clock=iter([0,1,31]).__next__
        f=Mock(return_value={})
        with self.assertRaisesRegex(ValueError,"historical_deadline_exceeded"):
            QueryBudget(clock=clock).call(f)
        f.assert_called_once()

    def test_mutation_rejected(self):
        from research.gold_v23.historical_recovery import QueryBudget,BoundedReader
        from unittest.mock import Mock
        b=Mock()
        with self.assertRaisesRegex(ValueError,"historical_read_only_required"):
            BoundedReader(b,QueryBudget())._request("POST","/v2/orders/history",auth=True)
        b._request.assert_not_called()

class AccountingEnrichmentTests(unittest.TestCase):
    def setUp(self):
        from research.gold_v23.historical_recovery import enrich_accounting
        self.enrich=enrich_accounting
        self.fixture=ObservedPartialFill()
        self.fixture.setUp()
        f=self.fixture
        self.scope=f.scope;self.cid=f.seed.client_id
        self.now=f.now
        self.recovered=f.replay() | dict(fill_ids=("f1","f2","f3"),order_ids=(101,102))
        self.backlog=dict(status="pending",anchor=f.seed.anchor,upper_bound=f.now,
            side=-1,contracts=4221,stop=3682.66,target=3673.19,
            entry_order_id=101,filled=4221,entry_price=float(f.entry["average_fill_price"]),
            entry_fee=1.65004912,contract_units=.001)
    def project(self,funding=None):
        return self.enrich(self.scope,self.cid,self.backlog,self.recovered,funding=funding,now=self.now)
    def test_missing_funding_remains_unknown(self):
        x=self.project()
        self.assertIsNone(x["net_usd"])
        self.assertIsNone(x["funding_paid"])
        self.assertAlmostEqual(x["gross_usd"],-7.78672,places=5)
        self.assertAlmostEqual(x["entry_fee"],1.65004912)
        self.assertAlmostEqual(x["exit_fees"],1.65087605)
        self.assertAlmostEqual(x["exchange_exit_at"],bo.stamp("2026-12-15T23:29:39.199589Z"))
    def test_verified_zero_funding(self):
        f=bo.FundingEvidence(self.scope,self.cid,0.,self.now,True,"fixture")
        self.assertAlmostEqual(self.project(f)["net_usd"],-11.08764517,places=5)
    def test_verified_funding_credit(self):
        f=bo.FundingEvidence(self.scope,self.cid,-.1,self.now,True,"fixture")
        self.assertAlmostEqual(self.project(f)["net_usd"],-10.98764517,places=5)
    def test_foreign_funding_remains_unknown(self):
        f=bo.FundingEvidence(Scope("999",777),self.cid,0.,self.now,True,"fixture")
        self.assertIsNone(self.project(f)["net_usd"])
    def test_incomplete_funding_remains_unknown(self):
        f=bo.FundingEvidence(self.scope,self.cid,0.,self.now,False,"fixture")
        self.assertIsNone(self.project(f)["net_usd"])
    def test_wrong_receipt_rejected(self):
        self.backlog["entry_order_id"]=999
        with self.assertRaisesRegex(ValueError,"accounting_evidence_mismatch"):self.project()
    def test_future_exit_rejected(self):
        self.recovered["last_fill"]=self.now+1
        with self.assertRaisesRegex(ValueError,"accounting_timestamp_mismatch"):self.project()

    def test_missing_fill_identities_rejected(self):
        self.recovered.pop("fill_ids")
        with self.assertRaisesRegex(ValueError,"accounting_fill_identity_required"):self.project()
    def test_duplicate_fill_identities_rejected(self):
        self.recovered["fill_ids"]=("f1","f1")
        with self.assertRaisesRegex(ValueError,"accounting_fill_identity_required"):self.project()
