"""Deterministic funding schedule checks; no broker access."""
import unittest
from btc_v2_research.loss_funding_schedule import (
    funding_effective_time,expected_holding_cycles,observation_status,INTERVAL_US,OBSERVATION_US)


class FundingScheduleTests(unittest.TestCase):
    def row(self,posted):
        return dict(transaction_type="funding",product_id=84,created_at=posted,
                    meta_data=dict(product_symbol="BTCUSD"))

    def effective(self,posted,**kwargs):
        options=dict(interval_seconds=28800,schedule_verified=True)
        options.update(kwargs)
        return funding_effective_time(self.row(posted),**options)

    def test_observed_delay_maps_to_schedule(self):
        c=INTERVAL_US*60000
        self.assertEqual(self.effective(c+292_007_344),c)
        self.assertEqual(self.effective(c),c)

    def test_no_inferred_schedule_or_late_attribution(self):
        c=INTERVAL_US*60000
        for kwargs in ({"schedule_verified":False},{"interval_seconds":3600}):
            with self.assertRaises(ValueError):self.effective(c,**kwargs)
        with self.assertRaises(ValueError):self.effective(c+OBSERVATION_US+1)

    def test_expected_holding_cycles(self):
        c=INTERVAL_US*60000
        cycles=expected_holding_cycles(opened_us=c-1,closed_us=c+INTERVAL_US+1,
            interval_seconds=28800,schedule_verified=True)
        self.assertEqual(cycles,(c,c+INTERVAL_US))

    def test_exact_boundary_is_ambiguous(self):
        c=INTERVAL_US*60000
        with self.assertRaises(ValueError):
            expected_holding_cycles(opened_us=c,closed_us=c+1,
                interval_seconds=28800,schedule_verified=True)

    def test_observation_does_not_claim_finality(self):
        c=INTERVAL_US*60000
        result=observation_status(cycles=(c,),observed_effective_times=(c,),
                                  now_us=c+OBSERVATION_US)
        self.assertEqual(result["status"],"observed_cycle_match")
        self.assertFalse(result["posting_finality_verified"])
        self.assertEqual(observation_status(cycles=(c,),observed_effective_times=(),
                        now_us=c+OBSERVATION_US)["status"],"missing_or_zero_funding_unverified")

    def test_duplicate_unexpected_or_unmatured_cycles(self):
        c=INTERVAL_US*60000
        for observed,now,reason in [
            ((c,c),c+OBSERVATION_US,"ambiguous_duplicate_cycle"),
            ((c-INTERVAL_US,),c+OBSERVATION_US,"unexpected_funding_cycle"),
            ((c,),c+1,"observation_window_open")]:
            self.assertEqual(observation_status(cycles=(c,),observed_effective_times=observed,
                                                now_us=now)["status"],reason)


if __name__=="__main__":
    unittest.main()
