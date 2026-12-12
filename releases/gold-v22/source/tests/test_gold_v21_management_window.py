import unittest
from unittest.mock import Mock, patch
from recover_trading.gold_v2_engine import Bar,quality,features
from recover_trading import gold_v2_mark_controller as mc

NOW=3600000
def sample():
    b=[Bar(NOW-(749-i)*300,100,101,99,100,0) for i in range(750)]
    for i in (45,60,80,100,120,140):
        b[i]=Bar(b[i].ts,100,130,99,100,0)
    return b
class ManagementWindowTests(unittest.TestCase):
    def test_old_anomalies_fixed_window(self):
        b=sample()
        self.assertEqual(quality(b,300,NOW),"historical_extreme_range_unverified")
        out=mc.management_report(b,NOW,signal_boundary=b[700].ts)
        self.assertEqual(out["status"],"observed")
        self.assertEqual(out["management_window"]["bars"],500)
        self.assertEqual(out["features"][300],features(b[-500:]))
    def test_old_episode_range_warning(self):
        b=sample()
        out=mc.management_report(b,NOW,signal_boundary=b[100].ts)
        self.assertEqual(out["status"],"observed")
        self.assertEqual(out["management_scope"],"tighten_stop_only")
    def test_missing_episode_rejected(self):
        self.assertEqual(mc.management_report(sample(),NOW)["status"],"data_unusable")
    def test_recent_anomaly_range_warning(self):
        b=sample();b[600]=Bar(b[600].ts,100,130,99,100,0)
        out=mc.management_report(b,NOW,signal_boundary=b[700].ts)
        self.assertEqual(out["status"],"observed")
        self.assertEqual(out["management_scope"],"tighten_stop_only")
    def test_current_shock_range_warning(self):
        b=sample();b[-1]=Bar(NOW,100,130,99,100,0)
        out=mc.management_report(b,NOW,signal_boundary=b[700].ts)
        self.assertEqual(out["status"],"observed")
        self.assertEqual(out["management_scope"],"tighten_stop_only")
    def test_stale_rejected(self):
        b=sample()
        self.assertEqual(mc.management_report(b,NOW+300,signal_boundary=b[700].ts)["status"],"data_unusable")
    def test_gap_rejected(self):
        b=sample();del b[700]
        self.assertEqual(mc.management_report(b,NOW,signal_boundary=b[690].ts)["status"],"data_unusable")
    def test_clean_history_unchanged(self):
        b=[Bar(NOW-(749-i)*300,100,101,99,100,0) for i in range(750)]
        out=mc.management_report(b,NOW,signal_boundary=b[700].ts)
        self.assertNotIn("management_window",out)
        self.assertEqual(out["features"][300],features(b))
    def test_complete_episode_history_preserved(self):
        b=sample();c=object.__new__(mc.MarkController)
        c.enabled=True;c.episodes=object();c.clock=lambda:NOW
        c.manage_cycle=Mock(return_value={"status":"holding"})
        seed={"signal_boundary":b[700].ts,"signal_provenance":{"signal_source":mc.MARK_SOURCE}}
        with patch.object(mc,"outstanding",return_value=[("fixture",seed)]):
            self.assertEqual(c.cycle({},b,demo_as_of=NOW)["status"],"holding")
        self.assertIs(c.manage_cycle.call_args.args[1],b)
        self.assertEqual(c.manage_cycle.call_args.args[0]["status"],"observed")
