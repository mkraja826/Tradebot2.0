import unittest
from btc_v2_research.weighted_entry import score,WEIGHTS

class WeightedEntryTests(unittest.TestCase):
    def test_directional_symmetry(self):
        for side in (1,-1):
            r=score({k:side for k in WEIGHTS})
            self.assertEqual(r["side"],side)
            self.assertEqual(r["coverage"],100)
            self.assertFalse(r["execution_eligible"])
    def test_missing_not_neutral(self):
        a=score({"structure":0})
        b=score({})
        self.assertEqual(a["coverage"],25)
        self.assertEqual(b["coverage"],0)
        self.assertEqual(a["details"]["structure"]["status"],"available")
        self.assertEqual(b["details"]["structure"]["status"],"unavailable")
    def test_no_missing_weight_redistribution(self):
        r=score({"structure":1,"flow":1,"depth":1})
        self.assertEqual(r["bullish"],60)
        self.assertEqual(r["side"],0)
    def test_conflicting_evidence(self):
        r=score({k:1 if k in ("structure","flow") else -1 for k in WEIGHTS})
        self.assertEqual(r["bullish"],45)
        self.assertEqual(r["bearish"],55)
        self.assertEqual(r["side"],0)
    def test_neutral(self):
        self.assertEqual(score(dict.fromkeys(WEIGHTS,0))["side"],0)
    def test_invalid_features(self):
        for v in (True,float("nan"),float("inf"),1.1,-1.1):
            with self.assertRaises(ValueError):
                score({"structure":v})
    def test_invalid_threshold(self):
        with self.assertRaises(ValueError):
            score({},threshold=101)
