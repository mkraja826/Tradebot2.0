import tempfile
import unittest
from btc_v2_research.adaptive_timing import observe,record_attempt
from btc_v2_research.demo_recovery_journal import RecoveryJournal

class TimingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.j=RecoveryJournal(self.tmp.name,"11")
        self.addCleanup(lambda:self.j.close())
    def check(self,t,side=1,strategy="ema_pullback",strength=45,qualified=True,flat=True):
        return observe(self.j,now=t,asof=t,decision=dict(side=side,strategy=strategy),
                       evidence=dict(strength=strength,margin=25,coverage=80),qualified=qualified,flat=flat)
    def test_distinct_observations(self):
        self.assertFalse(self.check(100)["confirmation"])
        self.assertFalse(self.check(100)["confirmation"])
        self.assertFalse(self.check(110)["confirmation"])
        self.assertTrue(self.check(115)["confirmation"])
    def test_change_direction_and_invalid_observation_reset(self):
        self.check(100)
        self.assertFalse(self.check(115,side=-1)["confirmation"])
        self.check(130,qualified=False)
        self.assertFalse(self.check(145,side=-1)["confirmation"])
    def test_long_gap_resets(self):
        self.check(100)
        self.assertFalse(self.check(300)["confirmation"])
    def test_strong_breakout_immediate(self):
        self.assertTrue(self.check(100,strategy="breakout_retest",strength=75)["confirmation"])
    def test_durable_cooldown(self):
        record_attempt(self.j,strength=45)
        self.check(100,flat=False)
        self.j.close();self.j=RecoveryJournal(self.tmp.name,"11")
        self.assertEqual(self.check(110)["cooldown_remaining"],180)
        self.assertFalse(self.check(289)["cooldown"])
        self.assertTrue(self.check(290)["cooldown"])
        self.assertFalse(self.check(290)["confirmation"])
        self.assertTrue(self.check(305)["confirmation"])
