from datetime import datetime,timezone
import unittest
from unittest.mock import Mock,patch
from recover_trading.gold_v2_entry_hours import orb_session,entry_pause_reason
from recover_trading.gold_v2_mark_hybrid import observe_mark


def stamp(value):return int(datetime.fromisoformat(value).timestamp())


class SessionTests(unittest.TestCase):
    def test_new_york_dst_changes_utc_anchor(self):
        winter=orb_session(stamp('2026-12-01T16:00:00+00:00'))
        summer=orb_session(stamp('2026-07-01T16:00:00+00:00'))
        self.assertEqual(datetime.fromtimestamp(winter[0],timezone.utc).hour,14)
        self.assertEqual(datetime.fromtimestamp(summer[0],timezone.utc).hour,13)
        self.assertEqual((winter[1]-winter[0],summer[1]-summer[0]),(23400,23400))

    def test_holiday_weekend_and_early_close_are_orb_only(self):
        self.assertIsNone(orb_session(stamp('2026-12-25T15:00:00+00:00')))
        saturday=stamp('2026-12-12T15:00:00+00:00')
        self.assertIsNone(orb_session(saturday))
        self.assertIsNone(entry_pause_reason(saturday)) # Existing global behavior preserved.
        bounds=orb_session(stamp('2026-12-24T15:00:00+00:00'))
        self.assertEqual(bounds[1]-bounds[0],12600)

    def test_shadow_failure_does_not_change_original_candidates(self):
        demo=Mock();demo._request.side_effect=OSError('fixture-volume-unavailable')
        reference=Mock();candidate=dict(family='mark_trend_pullback',direction='LONG')
        original=dict(status='observed',candidates=[candidate])
        with patch('recover_trading.gold_v2_mark_hybrid.collect_mark',return_value=({300:[],3600:[]},{})),\
             patch('recover_trading.gold_v2_mark_hybrid.collect_exact',return_value=[]),\
             patch('recover_trading.gold_v2_mark_hybrid.evaluate_mark',return_value=dict(original)):
            result=observe_mark(demo,reference,stamp('2026-12-01T16:00:00+00:00'),v22_shadow=True)
        self.assertEqual(result['mark_report']['candidates'],[candidate])
        self.assertIn('v22_shadow',result['mark_report'])
        self.assertNotIn('errors',result['mark_report'])
        self.assertFalse(result['execution_eligible'])
        self.assertEqual(demo._request.call_args.args[:2],('GET','/v2/history/candles'))


if __name__=='__main__':unittest.main()
