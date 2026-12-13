"""Real epoch -> sanitized snapshot -> existing dashboard read contract.

All journals, market/wallet exports, identities and services are fixtures.
No exchange interface is imported or called by this reporting path.
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch
import gold_reporting_snapshot as snapshot
import test_gold_reporting_snapshot as snapshot_fixture

class DashboardEpochTests(unittest.TestCase):
    def setUp(self):
        self.f=snapshot_fixture.SnapshotTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        package=ModuleType('fixture_gold_dashboard');package.__path__=[]
        p=patch.dict(sys.modules,{'fixture_gold_dashboard':package,'fixture_gold_dashboard.gold_reporting_snapshot':snapshot})
        p.start();self.addCleanup(p.stop)
        spec=importlib.util.spec_from_file_location('fixture_gold_dashboard.adapter',Path(__file__).with_name('gold_dashboard_adapter_payload.py'))
        self.adapter=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.adapter)
        self.exports=self.f.directory/'exports';self.exports.mkdir()
        self.old=self.f.f.now-30
        self.write_exports()
        self.f.publish()
        self.adapter.read_session=lambda **kw:snapshot.read_session(**kw,path=self.f.path,epoch=self.f.session.path,owner=os.geteuid())
    def episode(self,start,net=8):
        return dict(carry_in=False,opened=start,closed=start+10,direction='LONG',quantity=1,entry_price=100,
            gross_pnl=10,fees=2,net_before_funding=net)
    def write_exports(self,extra=()):
        now=self.f.f.now
        row=dict(symbol='XAUTUSD',available=True,observed_at=now,history_observed_at=now,
            status='entry_scanning_paused',history_complete=False,position_count=0,open_order_count=0,
            performance=dict(episodes=[self.episode(self.old),*extra]))
        current=dict(start=self.adapter.START,generated=now,execution_effect='none',markets=[row])
        wallet=dict(start_us=self.adapter.START*1000000,generated=now,execution_effect='none',markets={
            'XAUTUSD':dict(account_identity_matches_engine=True,status='signed_wallet_and_postings_observed',
                equity_usd=100,wallet_balance_usd=100,available_balance_usd=90,net_posted_trading_cashflow_usd=10)})
        for name,doc in (('current.json',current),('wallet.json',wallet)):(self.exports/name).write_text(json.dumps(doc))
    def read(self):return self.adapter.read_dashboard_exports(self.exports,now=self.f.f.now)
    def test_deployed_wallet_transactions_and_iso_observation_are_preserved(self):
        path=self.exports/'wallet.json';doc=json.loads(path.read_text())
        w=doc['markets']['XAUTUSD']
        w.update(observed_at='2026-12-13T06:00:00+00:00',transactions=[
            dict(at=1797141600,type='funding',asset='USD',amount='-0.25',ignored='private'),
            dict(at=1797141601,type='fee',asset='USD',amount=True),None])
        path.write_text(json.dumps(doc));data=self.read()['accounts']['GOLD']['wallet']
        self.assertEqual(data['observed_at'],1797141600)
        self.assertEqual(data['transactions'],[dict(at=1797141600,type='funding',asset='USD',amount=-0.25)])

    def test_deployed_protective_quantity_is_boolean_evidence(self):
        path=self.exports/'current.json';doc=json.loads(path.read_text())
        doc['markets'][0]['legs']=[dict(matching_quantity=x,reduce_only=True,valid_trigger=True,
            trigger=100,side='sell',type='stop_loss_order') for x in (True,False,1,None)]
        path.write_text(json.dumps(doc));rows=self.read()['accounts']['GOLD']['execution']['protective_orders']
        self.assertEqual([r['matching_quantity'] for r in rows],[True,False,None,None])
        self.assertTrue(all(r['trigger']==100 for r in rows))

    def test_zero_session_filters_history_without_resetting_wallet_or_rewriting_exports(self):
        before={p.name:p.read_bytes() for p in self.exports.iterdir()}
        data=self.read();gold=data['accounts']['GOLD']
        self.assertEqual(gold['observed_history']['episodes'],[])
        self.assertEqual(data['reporting_session']['next_trade_number'],1)
        self.assertEqual(data['reporting_session']['session_pnl'],'0')
        self.assertEqual(gold['wallet']['equity_usd'],100);self.assertEqual(gold['wallet']['net_posted_trading_cashflow_usd'],10)
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.exports.iterdir()})
    def test_journal_trade_one_is_separate_from_provisional_broker_pnl(self):
        f=self.f.f;f.now=(f.now//300+1)*300+30;boundary=f.now//300*300
        f.add_episode('new-journal-trade',boundary);self.write_exports([self.episode(boundary+2)]);self.f.publish()
        data=self.read();gold=data['accounts']['GOLD'];session=data['reporting_session']
        self.assertEqual(session['numbered_trade_count'],1);self.assertEqual(session['episodes'][0]['trade_number'],1)
        self.assertEqual(session['next_trade_number'],2);self.assertIsNone(session['session_pnl'])
        observed=gold['observed_history'];self.assertFalse(observed['history_complete_reported'])
        self.assertEqual(len(observed['episodes']),1);self.assertEqual(observed['episodes'][0]['net_before_funding'],8)
        self.assertNotIn('trade_number',observed['episodes'][0]);self.assertIsNone(gold['complete_strategy_pnl'])
    def test_missing_or_stale_epoch_never_restores_old_december_profit_history(self):
        for missing in (False,True):
            with self.subTest(missing=missing):
                self.f.f.now+=91;self.write_exports()
                if missing and self.f.session.path.exists():self.f.session.path.unlink()
                data=self.read();gold=data['accounts']['GOLD']
                self.assertEqual(data['reporting_session']['status'],'reporting_unavailable')
                self.assertIsNone(gold['observed_history']);self.assertEqual(gold['wallet']['wallet_balance_usd'],100)
                connector=self.adapter.read_current_execution_exports(self.exports,now=self.f.f.now)
                self.assertIsNone(connector['markets'][0]['performance'])
    def test_existing_cost_consistency_checks_still_withhold_invalid_pnl(self):
        f=self.f.f;f.now=(f.now//300+1)*300+30;boundary=f.now//300*300
        f.add_episode('new',boundary);self.f.publish();self.write_exports([self.episode(boundary+2,net=7)])
        row=self.read()['accounts']['GOLD']['observed_history']['episodes'][0]
        self.assertEqual(row['pnl_check'],'inconsistent');self.assertIsNone(row['net_before_funding'])

if __name__=='__main__':unittest.main()
