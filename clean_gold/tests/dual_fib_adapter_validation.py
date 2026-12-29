from datetime import datetime,timedelta,timezone
from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch
from clean_gold.dual_fib_scanner import DualFibScanner,consumed
from clean_gold.dual_fib import HOUR,FAST
from clean_gold.demo_order import bracket_payload
from clean_gold.indicators import Candle
from clean_gold.execution_ledger import ExecutionLedger
from pathlib import Path
import tempfile,json
t=datetime(2026,11,9,12,tzinfo=timezone.utc)
ts=int(t.timestamp())
class Market:
 def candles(self,frame,cutoff,count):
  d=timedelta(minutes=60 if frame=='1h' else 15)
  return [Candle(cutoff-(count-1-i)*d,101,99,100) for i in range(count)]
class Reader:
 def __init__(self):
  self.s=SimpleNamespace(flat=True,signed_size=0,product_id=181689,equity=D(10000),available_margin=D(10000),mark=D(100),contract_size=D('.001'),tick_size=D('.01'),lot_step=D(1),min_lots=D(1),leverage=D(20))
  self.orders=[]
 def snapshot(self,**kwargs):return self.s
 def complete_order_observation(self):return self.orders
class Ledger:
 def __init__(self):self.pending=[];self.fills=[]
 def unresolved(self):return self.pending
 def get(self,cid):return None
 def filled_entries(self):return self.fills
r=Reader();l=Ledger();c=SimpleNamespace(execution_frame='1m',leverage=D(20),lot_step=D(1),min_lots=D(1))
scanner=DualFibScanner(c,Market(),r,l)
signal=dict(strategy=HOUR,signal_time=ts,side=1,stop=99.8,impulse_key='1:123')
fast=dict(signal,strategy=FAST)
with patch('clean_gold.dual_fib_scanner.scan_frames',return_value={ts:[signal,fast]}):
    p=scanner.scan(t-timedelta(minutes=1),t);assert p['status']=='planned' and p['strategy']==HOUR
    payload=bracket_payload(p,r.s)
    assert D(payload['bracket_take_profit_price'])==D(102) and payload['size']==1000000 and payload['impulse_key']=='1:123'
    r.s.flat=False;assert scanner.scan(t-timedelta(minutes=1),t)['status']=='occupied';r.s.flat=True
    l.pending=[{}];assert scanner.scan(t-timedelta(minutes=1),t)['status']=='entry_pending';l.pending=[]
    r.orders=[{}];assert scanner.scan(t-timedelta(minutes=1),t)['status']=='open_orders';r.orders=[]
    l.fills=[{'payload':json.dumps(payload)}];assert scanner.scan(t-timedelta(minutes=1),t)['status']=='no_signal';l.fills=[]
    r.s.mark=D('100.02')
    try:bracket_payload(p,r.s)
    except ValueError:pass
    else:raise AssertionError('quote risk recheck failed')
with tempfile.TemporaryDirectory() as tmp:
    ledger=ExecutionLedger(str(Path(tmp)/'ledger.db'))
    with ledger.db() as db:
        columns=[x[1] for x in db.execute('PRAGMA table_info(demo_orders)').fetchall()]
    assert 'payload' in columns, columns
print('Dual scanner, legacy-compatible payload, shared slot, persisted impulse and quote-risk tests PASS')
