"""Disposable six-strategy integration tests; no exchange submissions."""
from copy import deepcopy
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch,Mock
from recover_trading.gold_v2_engine import Bar
from research.gold_v22.strategy_registry import Registry,NEW,FAMILIES
from recover_trading.gold_v2_mark_hybrid import observe_mark,append_v22_candidates
from recover_trading.gold_v22_entry_policy import project_reference
from recover_trading.gold_v21_scoring import score
from recover_trading.gold_v2_mark_entry import plan_mark
from test_gold_v2_mark_entry import envelope
from test_gold_v2_entry_adapter import PRODUCT,WALLET
from test_gold_v2_hybrid import NOW,ticker

class SixStrategies(unittest.TestCase):
    def packet(self,direction='LONG'):
        return dict(signals=[dict(family=f,status='candidate',direction=direction,
            evidence={'reference_close':12345}) for f in NEW])

    def test_runtime_opt_in_reuses_pipeline_but_invalid_data_does_not(self):
        for enabled,data_status in ((False,'observed'),(True,'observed'),(True,'data_unusable')):
            with self.subTest(enabled=enabled,data_status=data_status):
                primary={300:[Bar(3600000,100,101,99,100)],3600:[]}
                report=dict(status=data_status,candidates=[],features={300:{'atr':2}})
                with patch('recover_trading.gold_v2_mark_hybrid.collect_mark',return_value=(primary,{})),patch('recover_trading.gold_v2_mark_hybrid.collect_exact',return_value=[]),patch('recover_trading.gold_v2_mark_hybrid.evaluate_mark',return_value=report),patch('research.gold_v22.shadow_pipeline.evaluate',return_value=self.packet()) as hypotheses:
                    packet=observe_mark(Mock(),Mock(),NOW,v22_entries=enabled,adaptive_entry=True)
                self.assertEqual(len(packet['mark_report']['candidates']),3 if enabled and data_status=='observed' else 0)
                self.assertEqual(hypotheses.called,enabled and data_status=='observed')
                self.assertFalse(packet['execution_eligible'])

    def test_extra_feed_failure_preserves_existing_candidates(self):
        primary={300:[Bar(3600000,100,101,99,100)],3600:[]}
        retained=dict(family='mark_trend_pullback',direction='LONG')
        report=dict(status='observed',candidates=[retained],features={300:{'atr':2}})
        with patch('recover_trading.gold_v2_mark_hybrid.collect_mark',return_value=(primary,{})),patch('recover_trading.gold_v2_mark_hybrid.collect_exact',return_value=[]),patch('recover_trading.gold_v2_mark_hybrid.evaluate_mark',return_value=report),patch('research.gold_v22.shadow_pipeline.evaluate',side_effect=OSError('offline fixture')):
            packet=observe_mark(Mock(),Mock(),NOW,v22_entries=True,adaptive_entry=True)
        self.assertEqual(packet['mark_report']['candidates'],[retained])
        self.assertEqual(packet['mark_report']['status'],'observed')

    def test_candidates_keep_shared_mark_geometry_and_research_evidence(self):
        r=envelope()['mark_report'];r['features']={300:{'atr':2}}
        append_v22_candidates(r,self.packet(),100)
        for row in r['candidates'][-3:]:
            self.assertEqual((row['atr'],row['reference_close'],row['stop_distance_atr_hypothesis'],row['target_distance_atr_hypothesis']),(2,100,1.5,3.0))
            self.assertEqual(row['strategy_evidence']['reference_close'],12345)

    def test_invalid_market_report_cannot_be_promoted(self):
        r=dict(status='data_unusable',candidates=[]);before=deepcopy(r)
        append_v22_candidates(r,self.packet(),100)
        self.assertEqual(r,before)

    def test_only_verified_candidates_are_appended(self):
        r=envelope()['mark_report'];r['features']={300:{'atr':2}};n=len(r['candidates'])
        packet=self.packet();packet['signals'][0]['status']='volume_source_unverified'
        packet['signals'][1]['status']='opening_range_incomplete'
        append_v22_candidates(r,packet,100)
        self.assertEqual(len(r['candidates']),n+1)

    def test_all_six_persist_and_filter_excluded_families(self):
        with tempfile.TemporaryDirectory() as tmp:
            registry=Registry(Path(tmp)/'policy.sqlite');registry.initialize()
            for rev,f in enumerate(sorted(NEW)):
                registry.change(f,'enabled',expected_revision=rev,actor='owner-fixture')
            p=Registry(registry.path).snapshot();self.assertEqual(set(p['modes'].values()),{'enabled'})
            r=envelope();row=r['mark_report']['candidates'][0]
            r['mark_report']['candidates']=[dict(row,family=f) for f in (*FAMILIES,'mark_breakout_retest','mark_range_rejection')]
            self.assertEqual({c['family'] for c in project_reference(r,p)['mark_report']['candidates']},set(FAMILIES))
            self.assertEqual(len(registry.history()),3)

    def test_each_family_uses_existing_entry_sizing_sl_tp_for_both_sides(self):
        for family in FAMILIES:
            for direction in ('LONG','SHORT'):
                with self.subTest(family=family,direction=direction):
                    r=envelope();r['mark_report'].update(entry_policy='gold-v21-entry.1',macro_context='missing',features={3600:{'direction':1},900:{'direction':1}})
                    r['mark_report']['candidates']=[dict(r['mark_report']['candidates'][0],family=family,direction=direction)]
                    baseline=deepcopy(r);baseline['mark_report']['candidates'][0]['family']='mark_trend_pullback'
                    args=(ticker(1,100),ticker(42,110),PRODUCT,WALLET)
                    options=dict(reference_pid=1,allocation_fraction='.20',now=NOW,adaptive_entry=True)
                    actual=plan_mark(r,*args,**options);expected=plan_mark(baseline,*args,**options)
                    self.assertEqual(actual['status'],'proposed')
                    self.assertIn(family,actual['proposal']['reason'])
                    self.assertEqual({k:v for k,v in actual['proposal'].items() if k!='reason'},{k:v for k,v in expected['proposal'].items() if k!='reason'})
                    self.assertEqual(actual['entry_family'],family)

if __name__=='__main__':unittest.main()
