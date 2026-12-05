import sqlite3,json,subprocess,os,tempfile,time
from pathlib import Path
from decimal import Decimal as D
OUT=Path('/var/lib/recover-dashboard-current/wallet.json')
def get(path,sql):
 with sqlite3.connect('file:'+path+'?mode=ro',uri=True,timeout=2) as c:
  rows=c.execute(sql).fetchall()
  if len(rows)!=1:raise ValueError('identity_not_unique')
  return str(rows[0][0])
def main():
 try:
  b=get('/var/lib/recover-btc-v3-commissioning/btc_v3_demo_orders.sqlite3','select account from binding')
  g=get('/var/lib/recover-trading/gold-v2-mark-execution/episodes.sqlite','select account_id from gold_v2_runtime_owner')
  if b==g:raise ValueError('identity_collision')
  p=subprocess.run(['/usr/sbin/runuser','-u','support','--','/usr/bin/env','-i','HOME=/home/support','PATH=/usr/bin:/bin','PYTHONPATH=/home/support/Tradebot3.0-rebuild/src','PYTHONDONTWRITEBYTECODE=1','/home/support/Tradebot2.0/.venv/bin/python','/opt/recover-dashboard/december-wallet-probe.py'],input=json.dumps({'BTCUSD':b,'XAUTUSD':g}),text=True,capture_output=True,timeout=90,check=True)
  d=json.loads(p.stdout)
  assert d['start_us']==1796063400000000 and set(d['markets'])=={'BTCUSD','XAUTUSD'} and d['execution_effect']=='none'
  for m in d['markets'].values():
   if m.get('status')!='signed_wallet_and_postings_observed':continue
   totals=m['posting_totals_usd']
   known={'cashflow','commission','funding'}
   m['net_posted_trading_cashflow_usd']=str(sum((D(v) for k,v in totals.items() if k in known),D(0))) if known.intersection(totals) else None
   m['other_posting_types']=sorted(set(totals)-known)
   m['opening_equity_verified']=False
   m['wallet_reconciliation_status']='authenticated_postings_observed_not_opening_equity_reconciled'
 except Exception as e:
  d={'start_us':1796063400000000,'generated':int(time.time()),'execution_effect':'none','markets':{s:{'status':'unavailable','error_type':type(e).__name__} for s in ('BTCUSD','XAUTUSD')}}
 fd,path=tempfile.mkstemp(dir=OUT.parent)
 try:
  with os.fdopen(fd,'w') as f:json.dump(d,f,allow_nan=False)
  os.chmod(path,0o640);os.chown(path,0,OUT.parent.stat().st_gid);os.replace(path,OUT)
 finally:
  if os.path.exists(path):os.unlink(path)
if __name__=='__main__':main()
