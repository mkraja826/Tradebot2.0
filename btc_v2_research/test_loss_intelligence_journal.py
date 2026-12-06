"""Restart and optional integration regression tests without broker access."""
import tempfile
import unittest
from unittest.mock import Mock
from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.loss_intelligence_journal import LossIntelligenceJournal
from btc_v2_research.loss_intelligence_shadow import LossIntelligenceShadow


class DurableLossTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.journal = RecoveryJournal(self.root.name, "btc-demo")
        self.addCleanup(lambda: self.journal.close())
        self.adapter = LossIntelligenceJournal(self.journal)

    def reopen(self):
        self.journal.close()
        self.journal = RecoveryJournal(self.root.name, "btc-demo")
        self.adapter = LossIntelligenceJournal(self.journal)

    def bootstrap(self):
        self.adapter.initialize(verified_sequence=0, flat_verified=True,
                                settlement_checkpoint_verified=True)

    def closure(self, **kwargs):
        inputs = dict(account_id="btc-demo", symbol="BTCUSD", sequence=1,
                      net_pnl="-46.52", initial_risk_usd="50", reconciled=True,
                      fully_closed=True, market_recovered=False)
        inputs.update(kwargs)
        return self.adapter.record_close(**inputs)

    def test_requires_verified_bootstrap(self):
        self.assertIsNone(self.adapter.recovery())
        self.assertEqual(self.closure()["status"], "uninitialized")
        with self.assertRaises(ValueError):
            self.adapter.initialize(verified_sequence=0, flat_verified=True,
                                    settlement_checkpoint_verified=False)

    def test_restart_and_exactly_once(self):
        self.bootstrap()
        self.assertEqual(self.closure()["risk_multiplier"], "0.75")
        self.reopen()
        self.assertEqual(self.closure()["status"], "duplicate_or_old_close")
        self.assertEqual(self.closure(sequence=3)["status"], "closure_gap_requires_reconciliation")
        self.assertEqual(self.adapter.recovery().last_sequence, 1)
        self.assertEqual(self.closure(sequence=2)["risk_multiplier"], "0.50")
        with self.assertRaises(ValueError):
            self.bootstrap()

    def test_no_wrong_scope_or_incomplete_settlement(self):
        self.bootstrap()
        for inputs in ({"account_id":"gold-demo"}, {"symbol":"XAUTUSD"},
                       {"reconciled":False}, {"fully_closed":False}, {"net_pnl":None}):
            self.closure(**inputs)
        self.assertEqual(self.adapter.recovery().last_sequence, 0)

    def test_stop_state_survives_restart(self):
        args = dict(position_id="intent", side=1, entry=43692, mark=43200,
                    stop=42704, atr=200, tick="0.1", now=1000, asof=990,
                    structure_invalidated=True, trend_opposed=True, flow_opposed=False,
                    protection_verified=True, structure_stop=43000)
        self.assertEqual(self.adapter.stop(**args)["action"], "tighten")
        self.reopen()
        self.assertEqual(self.adapter.stop(**args)["action"], "hold")
        self.assertEqual(self.adapter.stop(**dict(args,now=1020,asof=1010))["action"], "exit")
        self.adapter.clear_stop()
        self.assertEqual(self.adapter.stop(**dict(args,now=1020,asof=1010))["adverse_count"], 1)

    def test_shadow_sizing_only(self):
        self.bootstrap()
        self.closure()
        shadow = LossIntelligenceShadow(self.journal)
        result = shadow.observe_entry(sizing={"quantity":45}, mark=43692, stop=42704,
                    contract_value="0.001", taker_fee="0.0005", slippage_fraction="0.001")
        self.assertEqual(result["quantity"],33)
        self.assertEqual(result["execution_effect"],"none")

    def test_two_completed_bars_not_duplicate_scans(self):
        shadow = LossIntelligenceShadow(self.journal)
        snapshot = dict(positions=[dict(size=45,entry="43692")], mark="43200",
                        orders=[dict(stop_order_type="stop_loss_order",stop_price="42704")])
        market = dict(context=dict(status="observed",asof=1000,atr=200,hour_trend=-1,
                                   checks={"prior_low":43000}),
                      five=[dict(time=300,close=42900),dict(time=600,close=42900)],
                      weighted={"features":{"flow":-0.9}})
        args = dict(snapshot=snapshot,market=market,saved={"entry_intent":"intent"},
                    protected=True,now=1000)
        self.assertEqual(shadow.observe_position(**args)["adverse_count"],1)
        self.assertEqual(shadow.observe_position(**args)["adverse_count"],1)
        market["context"]["asof"]=1300
        market["five"].append(dict(time=900,close=42900))
        self.assertEqual(shadow.observe_position(**dict(args,now=1300))["action"],"exit")

    def test_legacy_position_excluded(self):
        shadow = LossIntelligenceShadow(self.journal)
        self.assertEqual(shadow.observe_position(snapshot={"positions":[{}]},market={},
                            saved={},protected=True,now=1000)["status"],"unverified_position")


if __name__ == "__main__":
    unittest.main()
