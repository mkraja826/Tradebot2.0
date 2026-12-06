"""Settlement evidence tests: synthetic fixtures, no exchange access."""
import unittest
from unittest.mock import patch, Mock
from copy import deepcopy
from decimal import Decimal
from btc_v2_research.loss_settlement import settle_episode, apply_verified_settlement, fetch_wallet_window


class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.episode = dict(id="ep1", sequence=1, account_id="btc-demo", symbol="BTCUSD",
            start_us=100, end_us=900, initial_risk_usd="50", side="buy",
            entry_order_id=1, exit_order_ids=[2,3])
        self.orders = [dict(id=i, product_id=84, symbol="BTCUSD", side="buy" if i==1 else "sell",
                            reduce_only=i!=1) for i in (1,2,3)]
        self.fills = [dict(id=str(i), order_id=i, filled_at_us=t, product_id=84,
                           symbol="BTCUSD", settlement="USD", side="buy" if i==1 else "sell",
                           quantity=q, price=p, commission_usd=fee)
                      for i,t,q,p,fee in ((1,200,45,43692,"1.1"),(2,500,20,42704,"0.4"),
                                         (3,700,25,42704,"0.56443242"))]
        self.wallet = dict(account_id="btc-demo",asset_id=1,start_us=100,end_us=1000,
                           complete=True,rows=[
            dict(id=i,asset_id=1,product_id=84,created_at=t,transaction_type=k,amount=a)
            for i,t,k,a in ((1,710,"cashflow","-44.46"),(2,720,"commission","-2.06443242"),
                            (3,600,"funding","-0.50"))])
        self.args = dict(account_id="btc-demo",episode=self.episode,fills=self.fills,
                         orders=self.orders,wallet_window=self.wallet,flat_before_verified=True,
                         flat_after_verified=True,ownership_verified=True,posting_finality_verified=True,
                         broker_window_complete=True,ledger_semantics_verified=True)

    def test_full_loss_includes_funding_once(self):
        r=settle_episode(**self.args)
        self.assertEqual(r["status"],"verified")
        self.assertEqual(Decimal(r["net_pnl"]),Decimal("-47.02443242"))
        adapter=Mock()
        apply_verified_settlement(adapter,r,market_recovered=False)
        self.assertEqual(adapter.record_close.call_args.kwargs["net_pnl"],r["net_pnl"])

    def test_missing_proof_withheld(self):
        for k in ("flat_before_verified","flat_after_verified","ownership_verified",
                  "posting_finality_verified","broker_window_complete","ledger_semantics_verified"):
            self.assertEqual(settle_episode(**dict(self.args,**{k:False}))["status"],"unverified_evidence")

    def test_partial_or_unattributed_fills_withheld(self):
        self.assertEqual(settle_episode(**dict(self.args,fills=self.fills[:-1]))["status"],"settlement_withheld")
        fills=deepcopy(self.fills);fills[-1]["order_id"]=99
        self.assertEqual(settle_episode(**dict(self.args,fills=fills))["status"],"settlement_withheld")

    def test_mismatched_commission_and_duplicate_rows(self):
        self.wallet["rows"][1]["amount"]="-1"
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")
        self.wallet["rows"][1]["amount"]="-2.06443242"
        self.wallet["rows"].append(self.wallet["rows"][1])
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")

    def test_funding_credit_and_zero(self):
        self.wallet["rows"][-1]["amount"]="0.5"
        self.assertEqual(Decimal(settle_episode(**self.args)["net_pnl"]),Decimal("-46.02443242"))
        self.wallet["rows"].pop()
        self.assertEqual(Decimal(settle_episode(**self.args)["funding"]),Decimal(0))

    def test_other_product_and_boundary_withheld(self):
        self.wallet["rows"][-1]["product_id"]=85
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")
        self.wallet["rows"][-1].update(product_id=84,created_at=900)
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")

    def test_observed_demo_uuid_shape(self):
        for i,row in enumerate(self.wallet["rows"], 1):
            row.pop("id")
            row["uuid"] = "00000000-0000-4000-8000-" + str(i).zfill(12)
            row["user_id"] = "btc-demo"
        self.assertEqual(settle_episode(**self.args)["status"],"verified")
        self.wallet["rows"][1]["uuid"] = self.wallet["rows"][0]["uuid"]
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")
        self.wallet["rows"][1]["uuid"] = "invalid"
        self.assertEqual(settle_episode(**self.args)["status"],"settlement_withheld")

    def test_no_recovery_on_unverified(self):
        adapter=Mock()
        result=apply_verified_settlement(adapter,{"status":"settlement_withheld"},market_recovered=True)
        self.assertEqual(result["status"],"settlement_not_verified")
        adapter.record_close.assert_not_called()

    @patch("btc_v2_research.loss_settlement.verify_product")
    @patch("btc_v2_research.loss_settlement.check_evidence")
    def test_bounded_wallet_read(self, identity, product):
        transport=Mock()
        transport.get.side_effect=[[{"asset_symbol":"USD","asset_id":1}],
                                   {"contract_value":"0.001"},[{"asset_symbol":"USD","asset_id":1}]]
        transport.pages.return_value=[]
        r=fetch_wallet_window(transport,{"btc_id":"btc-demo"},start_us=100,end_us=900,now=1)
        self.assertTrue(r["complete"])
        self.assertEqual(identity.call_count,2)
        transport.pages.assert_called_once_with("/v2/wallet/transactions",
                     {"asset_ids":"1","start_time":100,"end_time":900})


if __name__=="__main__":
    unittest.main()
