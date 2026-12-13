"""Source-only V2.2 entry observation regression tests; no order execution."""
import unittest
from unittest.mock import Mock, patch
from recover_trading.gold_v2_engine import Bar
from recover_trading.gold_v2_mark_model import evaluate_mark
from recover_trading.gold_v2_mark_hybrid import observe_mark

NOW=3600000
def frames():
    return {s:[Bar(t,100,101,99,100,0)
            for t in range(NOW-249*s,NOW+1,s)] for s in (300,900,3600)}

class VolatilityAdvisory(unittest.TestCase):
    def test_historical_and_current_volatility_each_frame(self):
        for sec in (300,900,3600):
            for index in (140,-1):
                with self.subTest(sec=sec,index=index):
                    p=frames()
                    b=p[sec][index]
                    p[sec][index]=Bar(b.ts,100,131,99,100,0)
                    old=evaluate_mark(p,frames(),[],NOW)
                    new=evaluate_mark(p,frames(),[],NOW,volatility_advisory=True)
                    self.assertEqual(old["status"],"data_unusable")
                    self.assertEqual(new["status"],"observed")
                    self.assertTrue(new["data_quality"][str(sec)]["volatility_warnings"])
                    self.assertEqual(new["data_quality"][str(sec)]["corroborated"],[])
                    self.assertFalse(new["execution_eligible"])
                    self.assertEqual(new["execution_effect"],"none")

    def test_structure_checks_are_retained(self):
        for case in ("missing","gap","invalid_ohlc","nonfinite","stale"):
            with self.subTest(case=case):
                p=frames();b=p[300][140]
                if case=="missing":p[300]=[]
                elif case=="gap":p[300].pop(140)
                elif case=="invalid_ohlc":p[300][140]=Bar(b.ts,100,98,99,100,0)
                elif case=="nonfinite":p[300][140]=Bar(b.ts,100,float("nan"),99,100,0)
                elif case=="stale":p[300]=p[300][:-1]
                report=evaluate_mark(p,frames(),[],NOW,volatility_advisory=True)
                self.assertEqual(report["status"],"data_unusable")
                self.assertEqual(report["candidates"],[])

    def test_flat_prices_cannot_create_atr_based_signals(self):
        p=frames()
        p[300]=[Bar(b.ts,100,100,100,100,0) for b in p[300]]
        report=evaluate_mark(p,frames(),[],NOW,volatility_advisory=True)
        self.assertEqual(report["status"],"zero_atr")
        self.assertEqual(report["candidates"],[])

    def test_entry_uses_advisory_and_avoids_optional_proof_requests(self):
        p=frames()
        b=p[300][140];p[300][140]=Bar(b.ts,100,130,99,100,0)
        demo,ref=Mock(),Mock()
        with patch("recover_trading.gold_v2_mark_hybrid.collect_mark",
                   side_effect=[(p,{}),(p,{})]),              patch("recover_trading.gold_v2_mark_hybrid.collect_exact",
                   side_effect=AssertionError("optional proof request")) as proof,              patch("research.gold_v22.shadow_pipeline.evaluate",
                   return_value={"signals":[]}):
            r=observe_mark(demo,ref,NOW,v22_entries=True)
        proof.assert_not_called()
        self.assertEqual(r["mark_report"]["status"],"observed")
        self.assertEqual(r["mark_report"]["volatility_policy"],"advisory_only")
        self.assertFalse(r["execution_eligible"])
