"""Authenticated funding/fee provider tests, entirely offline."""
import unittest
from dataclasses import replace
from research.gold_v23.live_context import Context
from research.gold_v23.broker_observation import Seed
from research.gold_v23.macro_intelligence import MacroSnapshot,Point,Move
import test_live_market as market
from test_operational_binding import iso

class ContextTests(unittest.TestCase):
    setUp=market.MarketTests.setUp
    archive=market.MarketTests.archive
    collector_flat=market.MarketTests.collector_flat
    def provider(self,rows=(),cursor=None,macro=None):
        self.rows_context=list(rows);self.cursor_context=cursor;self.count=0
        self.b.product=lambda s:dict(id=777,symbol=s,taker_commission_rate=".0005")
        self.b.wallet=lambda:dict(result=[dict(asset_symbol="USD",asset_id=5,user_id=12345)])
        old=self.b._request
        def get(method,path,**kw):
            if path!="/v2/wallet/transactions":return old(method,path,**kw)
            self.assertEqual(method,"GET");self.assertTrue(kw["auth"]);self.assertTrue(kw["envelope"])
            self.assertEqual(kw["params"]["transaction_types"],"funding")
            self.count+=1;return dict(result=self.rows_context,meta=dict(after=self.cursor_context))
        self.b._request=get
        return Context(self.feed,clock=lambda:self.b.now,macro_source=macro)
    def row(self,ident=1,amount="-.25",**changes):
        return dict(id=ident,product_id=777,asset_id=5,asset_symbol="USD",transaction_type="funding",
            created_at=iso(216000),amount=amount)|changes
    def seed(self):return Seed("a"*32,215000,1,100,95,110)
    def test_authenticated_funding_cashflow_sign_and_real_fee_schedule(self):
        c=self.provider([self.row(),self.row(2,".10")]);x=c.collect(self.seed())
        self.assertAlmostEqual(x["funding_paid"],.15)
        self.assertTrue(x["funding"].valid(self.scope,self.seed(),self.b.now,216000))
        self.assertEqual(x["exit_fee_rate"],.0005)
    def test_complete_empty_funding_read_is_observed_zero(self):
        x=self.provider().collect(self.seed())
        self.assertEqual(x["funding_paid"],0)
        self.assertIsNotNone(x["funding"])
    def test_unknown_funding_never_defaults_to_zero(self):
        c=self.provider([self.row(),self.row()]);x=c.collect(self.seed())
        self.assertIsNone(x["funding_paid"]);self.assertIsNone(x["funding"])
    def test_cursor_conflict_and_foreign_wallet_fail_sanitized(self):
        c=self.provider([],cursor="repeat");x=c.collect(self.seed())
        self.assertIsNone(x["funding"]);self.assertEqual(self.count,2)
        self.b.wallet=lambda:dict(result=[dict(asset_symbol="USD",asset_id=5,user_id=999)])
        self.assertIsNone(c.collect(self.seed())["funding"])
    def test_foreign_product_funding_not_assigned_to_gold(self):
        x=self.provider([self.row(product_id=888)]).collect(self.seed())
        self.assertEqual(x["funding_paid"],0)
    def test_future_wrong_currency_and_wrong_transaction_are_unknown(self):
        for changes in (dict(created_at=iso(self.b.now+1)),dict(asset_symbol="INR"),dict(transaction_type="commission")):
            x=self.provider([self.row(**changes)]).collect(self.seed())
            self.assertIsNone(x["funding"])
    def test_missing_product_fee_does_not_hide_funding(self):
        c=self.provider([self.row()]);self.b.product=lambda s:dict(id=777,symbol=s)
        x=c.collect(self.seed());self.assertIsNone(x["exit_fee_rate"]);self.assertEqual(x["funding_paid"],.25)
    def test_macro_snapshot_and_missing_context_stay_distinct(self):
        now=self.b.now
        snapshot=MacroSnapshot(now,Move(Point(100,now-3600,now-3600),Point(100.1,now,now),"existing_feed"))
        x=self.provider(macro=lambda at:snapshot).collect()
        self.assertEqual(x["macro"],snapshot);self.assertGreater(x["macro_context"]["coverage"],0)
        y=Context(self.feed,clock=lambda:now).collect()
        self.assertIsNone(y["macro"]);self.assertEqual(y["macro_context"]["coverage"],0)
