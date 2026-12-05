import json
import tempfile
import unittest
from pathlib import Path
from tradebot.dashboard_export_adapter import read_dashboard_exports,read_current_execution_exports,START

class ExportReadOnlyTests(unittest.TestCase):
 def files(self,directory,now):
  episode={'opened':START+100,'closed':START+200,'direction':'LONG','carry_in':False,'net_before_funding':'3.5','fees':None}
  current={'start':START,'generated':now,'execution_effect':'none','markets':[{'symbol':'BTCUSD','available':True,'observed_at':now,'history_observed_at':now,'history_complete':True,'position_count':1,'open_order_count':2,'positions':[{'quantity':'2','entry_price':'50','credential':'never-export'}],'performance':{'episodes':[episode,dict(episode,opened=START-100,carry_in=True)]}}]}
  wallet={'start_us':START*1000000,'generated':now,'execution_effect':'none','markets':{'BTCUSD':{'status':'signed_wallet_and_postings_observed','account_identity_matches_engine':True,'equity_usd':'10','observed_at':now,'posting_totals_usd':{'funding':'-0.2','commission':None}}}}
  for name,data in [('current.json',current),('wallet.json',wallet)]:Path(directory,name).write_text(json.dumps(data))
 def test_account_separation_inception_and_missing_values(self):
  with tempfile.TemporaryDirectory() as directory:
   now=START+1000;self.files(directory,now);r=read_dashboard_exports(directory,now=now)
   self.assertFalse(r['stale']);btc=r['accounts']['BTC'];gold=r['accounts']['GOLD']
   self.assertEqual(btc['wallet']['equity_usd'],10)
   self.assertIsNone(btc['wallet']['available_balance_usd'])
   self.assertEqual(btc['wallet']['funding_postings_usd'],-.2)
   self.assertIsNone(btc['wallet']['commission_postings_usd'])
   self.assertEqual(len(btc['observed_history']['episodes']),1)
   self.assertEqual(btc['execution']['positions'][0]['quantity'],2)
   self.assertNotIn('credential',json.dumps(r))
   self.assertIsNone(gold['wallet']);self.assertIsNone(r['complete_strategy_pnl'])
 def test_stale_snapshots_withhold_values(self):
  with tempfile.TemporaryDirectory() as directory:
   now=START+1000;self.files(directory,now);r=read_dashboard_exports(directory,now=now+500)
   self.assertTrue(r['stale']);self.assertIsNone(r['accounts']['BTC']['wallet'])

 def test_connector_history_survives_missing_live_telemetry_without_leaking_fields(self):
  with tempfile.TemporaryDirectory() as directory:
   now=START+1000;self.files(directory,now)
   p=Path(directory,'current.json');current=json.loads(p.read_text())
   current['markets'][0]['available']=False
   p.write_text(json.dumps(current))
   r=read_current_execution_exports(directory,now=now)
   self.assertFalse(r['stale']);btc,gold=r['markets']
   self.assertTrue(btc['available']);self.assertFalse(gold['available'])
   self.assertEqual(len(btc['performance']['episodes']),1)
   self.assertNotIn('credential',json.dumps(r));self.assertNotIn('positions',btc)
   stale=read_current_execution_exports(directory,now=now+100)
   self.assertTrue(stale['stale']);self.assertFalse(stale['markets'][0]['available'])

if __name__=='__main__':unittest.main()
