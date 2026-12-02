import unittest
from decimal import Decimal
from btc_v2_research.adaptive_entry import evaluate, select_shadow
from btc_v2_research.weighted_entry import WEIGHTS, score

class AdaptiveEntryTests(unittest.TestCase):
    def test_baseline_unchanged(self):
        features={"structure":1,"flow":1,"depth":1}
        self.assertEqual(score(features)["side"],0)
        result=evaluate(features)
        self.assertEqual(result["side"],1)
        self.assertEqual(result["coverage"],60)
        self.assertEqual(result["bullish"],100)
        self.assertEqual(Decimal(result["allocation"]),Decimal(".05"))
        self.assertFalse(result["execution_eligible"])
    def test_low_coverage_blocks(self):
        self.assertEqual(evaluate({"structure":1,"flow":1})["side"],0)
    def test_empty_and_conflicting(self):
        self.assertEqual(evaluate({})["side"],0)
        self.assertEqual(evaluate(dict.fromkeys(WEIGHTS,0))["side"],0)
        self.assertEqual(evaluate({"structure":0.8,"flow":-1,"depth":0})["side"],0)
    def test_allocation_tiers(self):
        for strength, expected in [(39,0),(40,.05),(50,.10),(60,.15),(70,.20),(100,.20)]:
            result=evaluate(dict.fromkeys(WEIGHTS,strength/100))
            self.assertEqual(Decimal(result["allocation"]),Decimal(str(expected)))
    def test_direction_symmetry(self):
        for direction in (-1,1):
            result=evaluate(dict.fromkeys(WEIGHTS,direction*.8))
            self.assertEqual(result["side"],direction)
            self.assertFalse(result["execution_eligible"])
    def test_invalid_feature(self):
        for value in (True,float("nan"),float("inf"),1.1):
            with self.assertRaises(ValueError): evaluate({"flow":value})
    def test_range_strategy_and_missing_setup(self):
        evidence=evaluate(dict.fromkeys(WEIGHTS,.7))
        ctx={"status":"observed","regime":{"trend":"range_or_weak","volatility":"normal"},"candidates":{"range_reversion":1}}
        self.assertEqual(select_shadow(ctx,evidence)["strategy"],"range_reversion")
        ctx["candidates"]={}
        self.assertEqual(select_shadow(ctx,evidence)["side"],0)
    def test_stale_context_and_conflicting_setup(self):
        evidence=evaluate(dict.fromkeys(WEIGHTS,.7))
        ctx={"status":"stale","regime":{"trend":"bullish","volatility":"normal"},"candidates":{"continuation":1}}
        self.assertEqual(select_shadow(ctx,evidence)["side"],0)
        ctx["status"]="observed";ctx["candidates"]["continuation"]=-1
        self.assertEqual(select_shadow(ctx,evidence)["side"],0)
    def test_high_volatility_routing(self):
        evidence=evaluate(dict.fromkeys(WEIGHTS,.7))
        ctx={"status":"observed","regime":{"trend":"range_or_weak","volatility":"high"},"candidates":{"range_reversion":1,"breakout_retest":1}}
        self.assertEqual(select_shadow(ctx,evidence)["strategy"],"breakout_retest")
