"""Deterministic regression tests; no network, exchange or credentials."""
import unittest
from decimal import Decimal
from btc_v2_research.loss_stop_intelligence import StopState, evaluate_stop
from btc_v2_research.loss_recovery_intelligence import RecoveryState, apply_close, recovery_size


class StopTests(unittest.TestCase):
    def evaluate(self, state=None, **overrides):
        inputs = dict(state=state, position_id="p1", side=1, entry=43692,
                      mark=43200, stop=42704, atr=200, tick="0.1",
                      now=1000, asof=990, structure_invalidated=True,
                      trend_opposed=True, flow_opposed=False,
                      protection_verified=True, structure_stop=43000)
        inputs.update(overrides)
        return evaluate_stop(**inputs)

    def test_tightens_then_exits(self):
        first = self.evaluate()
        self.assertEqual((first.action, first.stop), ("tighten", Decimal("42950")))
        second = self.evaluate(first.state, now=1020, asof=1010)
        self.assertEqual(second.action, "exit")

    def test_short_symmetry(self):
        first = self.evaluate(side=-1, mark=44000, stop=44680, structure_stop=44300)
        self.assertEqual((first.action, first.stop), ("tighten", Decimal("44350")))
        second = self.evaluate(first.state, side=-1, mark=44000, stop=44680,
                               structure_stop=44300, now=1020, asof=1010)
        self.assertEqual(second.action, "exit")

    def test_no_widening(self):
        self.assertEqual(self.evaluate(structure_stop=42600).action, "hold")
        self.assertEqual(self.evaluate(side=-1, mark=44000, stop=44680,
                                       structure_stop=45000).action, "hold")

    def test_duplicate_and_gap(self):
        first = self.evaluate()
        repeated = self.evaluate(first.state)
        self.assertEqual(repeated.state, first.state)
        self.assertEqual(repeated.action, "hold")
        gap = self.evaluate(first.state, now=1200, asof=1190)
        self.assertEqual(gap.state.adverse_count, 1)

    def test_missing_and_stale(self):
        first = self.evaluate()
        for overrides in ({"now": 1200}, {"flow_opposed": None, "asof": 991},
                          {"protection_verified": False}, {"mark": "NaN", "asof": 991}):
            with self.subTest(overrides=overrides):
                proposal = self.evaluate(first.state, **overrides)
                self.assertEqual(proposal.action, "hold")

    def test_position_change_resets_and_profitable_hold(self):
        first = self.evaluate()
        self.assertEqual(self.evaluate(first.state, position_id="p2",
                                       asof=991).state.adverse_count, 1)
        self.assertEqual(self.evaluate(first.state, mark=44000, asof=991).action, "hold")

    def test_requires_structure_and_second_signal(self):
        self.assertEqual(self.evaluate(structure_invalidated=False).action, "hold")
        self.assertEqual(self.evaluate(trend_opposed=False, flow_opposed=False).action, "hold")
        self.assertEqual(self.evaluate(mark=42600).reason, "exchange_stop_crossed")

class RecoveryTests(unittest.TestCase):
    def close(self, state, **overrides):
        inputs = dict(account_id="btc-demo", symbol="BTCUSD",
                      sequence=state.last_sequence+1, net_pnl="-46.52",
                      initial_risk_usd="50", reconciled=True, fully_closed=True,
                      market_recovered=False)
        inputs.update(overrides)
        return apply_close(state, **inputs)

    def test_loss_ladder_and_floor(self):
        state = RecoveryState("btc-demo")
        for expected in ("0.75", "0.50", "0.25", "0.25"):
            state, reason = self.close(state)
            self.assertEqual(state.multiplier, Decimal(expected))
            self.assertEqual(reason, "reduce_risk_after_loss")

    def test_no_duplicate_gap_wrong_account_or_partial(self):
        state, _ = self.close(RecoveryState("btc-demo"))
        for overrides in ({"sequence": 1}, {"sequence": 3}, {"symbol":"XAUTUSD"},
                          {"account_id":"gold-demo"}, {"fully_closed":False},
                          {"reconciled":False}, {"net_pnl":None}):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.close(state, **overrides)[0], state)

    def test_gradual_recovery_only_after_confirmed_wins(self):
        state = RecoveryState("btc-demo", loss_level=3)
        state, _ = self.close(state, net_pnl=10, market_recovered=False)
        self.assertEqual(state.consecutive_wins, 0)
        for expected in (3, 2, 2, 1, 1, 0):
            state, _ = self.close(state, net_pnl=10, market_recovered=True)
            self.assertEqual(state.loss_level, expected)

    def test_size_is_a_cap_and_can_be_zero(self):
        state = RecoveryState("btc-demo", loss_level=1)
        result = recovery_size(state=state, baseline_quantity=45,
                               risk_per_contract_usd="1.04", baseline_risk_budget_usd="46.8")
        self.assertEqual(result["quantity"], 33)
        self.assertEqual(recovery_size(state=state, baseline_quantity=1,
                                      risk_per_contract_usd=1, baseline_risk_budget_usd=1)["quantity"], 0)
        self.assertEqual(recovery_size(state=RecoveryState("btc-demo"), baseline_quantity=45,
                                      risk_per_contract_usd=1, baseline_risk_budget_usd=10)["quantity"], 10)


if __name__ == "__main__":
    unittest.main()
