import json,sys,time
from datetime import datetime,timezone
from decimal import Decimal as D
from tradebot.delta import DeltaDemo,DEMO_API
from tradebot.local_readonly_provision_v3 import load,config_dir
from tradebot.fire_reconciliation import normalize_posting,unique
from tradebot.equity_receipt import validate_receipt
START=1796063400000000
expected=json.load(sys.stdin)
data=load(config_dir())
out={'start_us':START,'generated':int(time.time()),'execution_effect':'none','markets':{}}
for s,pid in [('BTCUSD','84'),('XAUTUSD','181689')]:
 stage='identity'
 try:
  cfg=data[s]
  child=DeltaDemo(cfg['key'],cfg['secret'],allow_orders=False)
  stage='demo_readonly_scope'
  assert child.base_url==DEMO_API and child.allow_orders is False
  stage='preferences'
  pref=child._request('GET','/v2/users/trading_preferences',auth=True)['result']
  stage='journal_account_identity'
  assert str(pref['user_id'])==str(expected[s])
  stage='isolated_margin_mode'
  mode=pref.get('margin_mode')
  assert mode in (None,'isolated')
  margin_evidence='isolated_explicit' if mode=='isolated' else 'not_returned_by_child_preferences'
  stage='wallet'
  wallet=child.wallet_balances()
  equity=wallet['meta']['net_equity']
  obs=validate_receipt(equity,wallet['equity_read_receipt'],now=datetime.now(timezone.utc))
  usd,=(x for x in wallet['balances'] if x.get('asset_symbol')=='USD')
  assert usd.get('user_id') is None or str(usd['user_id'])==str(expected[s])
  end=int(obs.timestamp()*1000000)
  stage='postings'
  rows=[]
  for a in range(START,end,86400000000):
   b=min(a+86400000000,end)
   raw=child.wallet_postings(a,b)
   assert all(x.get('user_id') is None or str(x['user_id'])==str(expected[s]) for x in raw)
   rows.extend(normalize_posting(x) for x in raw)
  rows=unique(rows)
  assert all(START<=x['at_us']<=end and x['product_id'] in (None,pid) for x in rows)
  totals={};counts={}; nonusd=0
  for x in rows:
   if x['asset']!='USD':nonusd+=1;continue
   k=x['type']; totals[k]=totals.get(k,D(0))+D(x['amount']);counts[k]=counts.get(k,0)+1
  out['markets'][s]={'status':'signed_wallet_and_postings_observed','observed_at':obs.isoformat(),'equity_usd':str(equity),'wallet_balance_usd':str(usd['balance']) if usd.get('balance') is not None else None,'available_balance_usd':str(usd['available_balance']) if usd.get('available_balance') is not None else None,'posting_count':len(rows),'non_usd_postings':nonusd,'posting_totals_usd':{k:str(v) for k,v in totals.items()},'posting_counts':counts,'end_us':end,'opening_equity_verified':False,'account_identity_matches_engine':True,'margin_mode_evidence':margin_evidence}
 except Exception as e:
  out['markets'][s]={'status':'unavailable','stage':stage,'error_type':type(e).__name__}
print(json.dumps(out,allow_nan=False))
