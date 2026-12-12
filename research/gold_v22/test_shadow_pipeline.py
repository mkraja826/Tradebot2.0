import unittest
from copy import deepcopy
from research.gold_v22.shadow_pipeline import evaluate
from research.gold_v22.signal_hypotheses import Bar
from research.gold_v22.strategy_registry import FAMILIES
from research.gold_v22.offline_replay import shadow_signals


class ShadowPipelineTests(unittest.TestCase):
    def setUp(self):
        self.rows=[Bar(300*(i+1),100,102,98,100,0) for i in range(30)]
        self.primary={300:self.rows};self.now=self.rows[-1].ts

    def test_exactly_three_research_families_without_dispatch(self):
        before=deepcopy(self.primary);r=evaluate(self.primary,self.now)
        self.assertEqual(len(r['signals']),3);self.assertEqual(self.primary,before)
        self.assertFalse(r['execution_eligible']);self.assertEqual(r['execution_effect'],'none')
        self.assertTrue(all(x['execution_eligible'] is False for x in r['signals']))

    def test_mark_volume_never_becomes_vwap_input(self):
        r=evaluate(self.primary,self.now)
        self.assertEqual(r['signals'][1]['status'],'volume_source_unverified')
        self.assertEqual(r['signals'][0]['status'],'no_signal')

    def test_pause_affects_only_named_strategy_observation(self):
        p=dict(modes=dict(FAMILIES));p['modes']['mark_volatility_expansion']='paused'
        r=evaluate(self.primary,self.now,policy=p)
        self.assertEqual(r['signals'][0]['status'],'strategy_paused')
        self.assertEqual(r['signals'][1]['status'],'volume_source_unverified')

    def test_traded_volume_uses_closed_bars_and_session_completeness(self):
        volume=dict(symbol='XAUTUSD',environment='demo',price_basis='traded',
                    bars=[Bar(b.ts,b.o,b.h,b.l,b.c,2) for b in self.rows])
        r=evaluate(self.primary,self.now,trade_volume=volume)
        self.assertEqual(r['signals'][1]['status'],'dispersion_unverified')
        volume['bars'][-1]=Bar(self.now+300,100,102,98,100,2)
        self.assertEqual(evaluate(self.primary,self.now,trade_volume=volume)['signals'][1]['status'],'input_unverified')

    def test_orb_missing_session_does_not_change_other_families(self):
        r=evaluate(self.primary,self.now,session=None)
        self.assertEqual(r['signals'][2]['status'],'outside_session')
        self.assertEqual(r['signals'][0]['status'],'no_signal')

    def test_existing_replay_accepts_persisted_shadow_signals_only(self):
        packet=evaluate(self.primary,self.now)
        signal=packet['signals'][0]
        signal.update(status='candidate',direction='LONG')
        rows=shadow_signals(packet)
        self.assertEqual((len(rows),rows[0].family),(1,'mark_volatility_expansion'))
        packet['execution_eligible']=True
        with self.assertRaises(ValueError):shadow_signals(packet)


if __name__=='__main__':unittest.main()
