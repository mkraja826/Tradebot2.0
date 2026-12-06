"""Observed ledger metadata, not simulated proof of finality."""
import unittest
from copy import deepcopy
from btc_v2_research.loss_settlement_evidence import audit_episode_metadata, AuditedSettlementSource


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.ep=dict(account_id="11",symbol="BTCUSD",side="buy",start_us=100,
            end_us=900,entry_order_id=1,exit_order_ids=[2])
        self.fills=[dict(id="entry",order_id=1,filled_at_us=200,side="buy",
            quantity=45,price="43692",commission_usd="1.1",symbol="BTCUSD",product_id=84,settlement="USD"),
            dict(id="exit",order_id=2,filled_at_us=700,side="sell",
            quantity=45,price="42704",commission_usd="0.9",symbol="BTCUSD",product_id=84,settlement="USD")]
        self.wallet=dict(account_id="11",asset_id=1,complete=True,start_us=100,end_us=900,rows=[])
        self.add(1,210,"commission","-1.1",fill_uuid="entry",amount_without_gst="1",gst=".1")
        self.add(2,710,"commission","-.9",fill_uuid="exit",amount_without_gst=".8",gst=".1")
        self.add(3,720,"cashflow","-44.46",position_size="45",entry_price="43692",exit_price="42704")

    def add(self,i,t,k,a,**meta):
        self.wallet["rows"].append(dict(id=i,asset_id=1,user_id="11",product_id=84,
            created_at=t,transaction_type=k,amount=a,meta_data=dict(product_symbol="BTCUSD",**meta)))

    def audit(self,**overrides):
        args=dict(account_id="11",episode=self.ep,fills=self.fills,wallet_window=self.wallet,
                  holding_interval_verified=True)
        args.update(overrides)
        return audit_episode_metadata(**args)

    def test_metadata_match_is_not_finality(self):
        r=self.audit()
        self.assertEqual(r["status"],"observed_metadata_match")
        self.assertEqual(r["gross_pnl"],"-44.460")
        self.assertFalse(r["posting_finality_verified"])

    def test_commission_uuid_and_gst_are_independently_verified(self):
        meta=self.wallet["rows"][0]["meta_data"]
        meta["fill_uuid"]="wrong"
        self.assertEqual(self.audit()["reason"],"commission_metadata_mismatch")
        meta["fill_uuid"]="entry";meta["gst"]=".2"
        self.assertEqual(self.audit()["reason"],"commission_metadata_mismatch")

    def test_funding_requires_commissioned_effective_time(self):
        self.add(4,500,"funding",".2")
        self.assertEqual(self.audit()["reason"],"funding_effective_time_uncommissioned")
        self.assertEqual(self.audit(funding_effective_time=lambda row:100)["reason"],
                         "funding_holding_interval_mismatch")
        r=self.audit(funding_effective_time=lambda row:450)
        self.assertEqual(r["status"],"observed_metadata_match")
        self.assertEqual(r["funding"],"0.2")
        self.assertFalse(r["posting_finality_verified"])

    def test_signed_short_cashflow(self):
        self.ep["side"]="sell";self.fills[0]["side"]="sell";self.fills[1]["side"]="buy"
        self.wallet["rows"][2]["meta_data"]["position_size"]="-45"
        self.wallet["rows"][2]["amount"]="44.46"
        self.assertEqual(self.audit()["gross_pnl"],"44.460")

    def test_aggregate_cashflow_matches_fill_prices_and_size(self):
        self.wallet["rows"][2]["meta_data"]["entry_price"]="44000"
        self.wallet["rows"][2]["meta_data"]["exit_price"]="43012"
        self.assertEqual(self.audit()["reason"],"wallet_fill_reconciliation_mismatch")

    def test_missing_commission_and_foreign_account_withheld(self):
        row=self.wallet["rows"].pop(0)
        self.assertEqual(self.audit()["reason"],"wallet_fill_reconciliation_mismatch")
        self.wallet["rows"].append(row);row["user_id"]="22"
        self.assertEqual(self.audit()["reason"],"wallet_identity_or_coverage")

    def test_duplicate_ledger_identity_and_unverified_interval(self):
        self.assertEqual(self.audit(holding_interval_verified=False)["reason"],
                         "scope_or_holding_interval_unverified")
        self.wallet["rows"].append(deepcopy(self.wallet["rows"][0]))
        self.assertEqual(self.audit()["reason"],"wallet_identity_or_coverage")

    def test_audited_source_rejects_missing_finality_and_metadata(self):
        scope=dict(account_id="11",after_us=100,through_us=900,after_sequence=0)
        args=dict(account_id="11",episode=self.ep,fills=self.fills,wallet_window=self.wallet,
                  posting_finality_verified=True,flat_before_verified=True,flat_after_verified=True,
                  ownership_verified=True,broker_window_complete=True,ledger_semantics_verified=True)
        batch=dict(scope,complete_final_coverage=True,episodes=[dict(settlement=args)])
        self.assertFalse(AuditedSettlementSource(provider=lambda **kwargs:batch)(**scope)["complete_final_coverage"])
        source=AuditedSettlementSource(provider=lambda **kwargs:batch,
                                       funding_cycle_audit=lambda **kwargs:True)
        self.assertTrue(source(**scope)["complete_final_coverage"])
        self.assertFalse(AuditedSettlementSource(provider=lambda **kwargs:batch,
                         funding_cycle_audit=lambda **kwargs:False)(**scope)["complete_final_coverage"])
        args["posting_finality_verified"]=False
        self.assertFalse(source(**scope)["complete_final_coverage"])
        args["posting_finality_verified"]=True
        self.wallet["rows"][0]["meta_data"]["fill_uuid"]="unknown"
        self.assertFalse(source(**scope)["complete_final_coverage"])
        self.assertFalse(AuditedSettlementSource(provider=None)(**scope)["complete_final_coverage"])


if __name__=="__main__":
    unittest.main()
