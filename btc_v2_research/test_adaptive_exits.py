import unittest
from btc_v2_research.adaptive_exits import initial_stop,intelligent_stop,intelligent_profit

class AdaptiveExitTests(unittest.TestCase):
    def test_initial_bracket(self):
        for side in (1,-1):
            p=initial_stop(100,side,1,100-side)
            self.assertTrue(p["research_eligible"])
            self.assertFalse(p["execution_eligible"])
            self.assertAlmostEqual(p["initial_risk"],1.25)
    def test_excessive_volatility(self):
        self.assertFalse(initial_stop(100,1,10)["research_eligible"])
    def test_no_widening(self):
        for side in (1,-1):
            stop=100+side*2
            p=intelligent_stop(side,100,stop,100+side*3,2,1)
            self.assertGreaterEqual(side*(p["stop"]-stop),0)
    def test_profit_lock(self):
        for side in (1,-1):
            p=intelligent_stop(side,100,100-side,100+side*1.5,1,1)
            self.assertAlmostEqual(p["stop"],100+side*.2)
    def test_trail(self):
        for side in (1,-1):
            p=intelligent_stop(side,100,100-side,100+side*4,1,1)
            self.assertAlmostEqual(p["stop"],100+side*2.5)
    def test_profit_targets(self):
        for side in (1,-1):
            self.assertEqual(intelligent_profit(side,100,100,1,1,True)["target"],100+side*3)
            self.assertEqual(intelligent_profit(side,100,100,1,1,False)["target"],100+side*2)
    def test_early_exit(self):
        for side in (1,-1):
            self.assertTrue(intelligent_profit(side,100,100+side,1,1,False,-side*.3)["exit_requested"])
            self.assertFalse(intelligent_profit(side,100,100+side,1,1,False,None)["exit_requested"])
    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            intelligent_stop(1,100,99,101,0,1)
        with self.assertRaises(ValueError):
            intelligent_profit(1,100,101,1,1,False,2)
