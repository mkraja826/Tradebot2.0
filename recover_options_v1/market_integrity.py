"""Bounded public GET captures and offline order-book integrity validation.

No credentials, private endpoints, trading transport or automatic reconnection.
REST snapshots do not prove individual resting-quote age or future liquidity.
"""
import argparse, copy, datetime, hashlib, json, math, pathlib, re, time, unittest, urllib.request, zlib
from decimal import Decimal
from demo_broker import BrokerError, NoRedirect, number
from market_data import SYMBOL

BASES={'demo':'https://cdn-ind.testnet.deltaex.org','production_public':'https://api.india.delta.exchange'}

def capture(environment,kind,symbol):
    if environment not in BASES or kind not in ('products','tickers','l2orderbook') or not SYMBOL.fullmatch(symbol):
        raise BrokerError('public capture scope')
    url=BASES[environment]+'/v2/'+kind+'/'+symbol
    start=time.time();mono=time.monotonic()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(urllib.request.Request(url,headers={'Accept':'application/json','User-Agent':'RecoverOptionsIntegrity/1.0'},method='GET'),timeout=12) as r:
        raw=r.read(2_000_001)
    end=time.time()
    if len(raw)>2_000_000:raise BrokerError('public response too large')
    obj=json.loads(raw)
    if obj.get('success') is not True or not isinstance(obj.get('result'),dict):raise BrokerError('public response schema')
    return dict(environment=environment,kind=kind,symbol=symbol,url=url,started_at=start,received_at=end,
                elapsed_monotonic=time.monotonic()-mono,sha256=hashlib.sha256(raw).hexdigest(),response=obj,
                execution_enabled=False)

def age(stamp,received,max_age=5):
    # Documented epoch microseconds, not guessed by repeated division.
    if type(stamp) is not int or not 10**15<=stamp<10**16 or type(received) not in (int,float) or not math.isfinite(received):
        raise BrokerError('unknown timestamp units')
    seconds=received-stamp/1e6
    if not 0<=seconds<=max_age:raise BrokerError('stale or future market data')
    return seconds

def product_spec(p,symbol):
    m=re.fullmatch(r'([CP])-(BTC|ETH)-(\d+(?:\.\d+)?)-(\d{6})',symbol)
    if not m or p.get('symbol')!=symbol or type(p.get('id')) is not int or p['id']<=0:raise BrokerError('product identity')
    if p.get('contract_type')!=('call_options' if m[1]=='C' else 'put_options') or p.get('notional_type')!='vanilla':raise BrokerError('unsupported payoff')
    if p.get('contract_unit_currency')!=m[2] or p.get('quoting_asset',{}).get('symbol')!='USD' or p.get('settling_asset',{}).get('symbol')!='USD':raise BrokerError('unverified premium units')
    expiry=datetime.datetime.fromisoformat(p['settlement_time'].replace('Z','+00:00'))
    if expiry.tzinfo is None or expiry.astimezone(datetime.timezone.utc).strftime('%d%m%y')!=m[4]:raise BrokerError('settlement identity')
    mult=number(p['contract_value']);tick=number(p['tick_size'])
    if mult<=0 or tick<=0 or number(p['strike_price'])!=number(m[3]):raise BrokerError('invalid product units')
    return dict(product_id=p['id'],multiplier=str(mult),tick_size=str(tick),expiry=expiry.timestamp(),
                state=p.get('state'),trading_status=p.get('trading_status'),premium_units='USD_per_underlying_unit',
                contract_units=m[2],greek_units_verified=False,implied_vol_units_verified=False,
                fee_rates={k:p.get(k) for k in ('maker_commission_rate','taker_commission_rate')},
                premium_commission_cap=(p.get('product_specs') or {}).get('premium_commission_rate'),
                fee_total_verified=False)

def levels(rows,descending=False):
    if not isinstance(rows,list) or not 0<len(rows)<=1000:raise BrokerError('missing or excessive depth')
    out=[];last=None
    for r in rows:
        p=number(r['price']);q=number(r['size'])
        if p<=0 or q<=0 or q!=q.to_integral_value() or (last is not None and (p>=last if descending else p<=last)):
            raise BrokerError('invalid depth ordering or size')
        out.append((p,int(q)));last=p
    return out

def rest_book(product,book,symbol,received,side,size,limit):
    if side not in ('buy','sell') or type(size) is not int or size<=0:raise BrokerError('invalid depth request')
    spec=product_spec(product,symbol);tick=number(spec['tick_size']);limit=number(limit)
    if limit<=0 or limit%tick:raise BrokerError('invalid limit tick')
    if book.get('symbol')!=symbol:raise BrokerError('book identity')
    seconds=age(book.get('last_updated_at'),received)
    bids=levels(book['buy'],True);asks=levels(book['sell'])
    if bids[0][0]>=asks[0][0] or any(p%tick for p,q in bids+asks):raise BrokerError('crossed or off-tick book')
    available=sum(q for p,q in (asks if side=='buy' else bids) if p<=limit) if side=='buy' else sum(q for p,q in bids if p>=limit)
    reasons=[]
    if available<size:reasons.append('insufficient_observed_limit_depth')
    if spec['expiry']<=received:reasons.append('expired_product')
    if spec['state']!='live' or spec['trading_status']!='operational':reasons.append('product_not_operational')
    return dict(symbol=symbol,observed_available_contracts=available,requested_contracts=size,
                book_age_seconds=seconds,observed_depth_sufficient=available>=size,
                structural_checks_passed=not reasons,reasons=reasons,product=spec,
                individual_quote_age_verified=False,continuous_sequence_verified=False,
                future_fill_guaranteed=False,execution_enabled=False)

class SequenceBook:
    """Documented ob_updates snapshot/update protocol, seq +1 and CRC32.
    A gap, bad checksum, disconnect or malformed update invalidates the book.
    Caller must obtain a new snapshot; a REST book cannot seed this sequence.
    """
    def __init__(self,symbol):
        if not SYMBOL.fullmatch(symbol):raise BrokerError('option symbol required')
        self.symbol=symbol;self.invalidate()
    def invalidate(self):self.seq=None;self.sides={'a':{},'b':{}};self.last=None;self.timestamp=None
    @staticmethod
    def checksum(sides):
        parts=[]
        for side in ('a','b'):
            pairs=sorted(sides[side].items(),reverse=side=='b')[:10]
            parts.append(','.join(p+':'+q for _,(p,q) in pairs))
        return zlib.crc32('|'.join(parts).encode()) & 0xffffffff
    def apply(self,msg,received):
        try:
            if msg.get('type')!='ob_updates' or msg.get('sy')!=self.symbol:raise BrokerError('stream identity')
            age(msg.get('ts'),received)
            if type(msg.get('seq')) is not int or msg['seq']<0:raise BrokerError('invalid sequence')
            payload=json.dumps(msg,sort_keys=True,allow_nan=False)
            if self.seq==msg['seq'] and self.last==payload:return False
            action=msg.get('action')
            if action=='snapshot':sides={'a':{},'b':{}}
            elif action=='update' and self.seq is not None and msg['seq']==self.seq+1:
                if msg['ts']<self.timestamp:raise BrokerError('timestamp regression')
                sides=copy.deepcopy(self.sides)
            else:raise BrokerError('snapshot required after sequence gap or error')
            for side in ('a','b'):
                rows=msg.get(side)
                if not isinstance(rows,list) or len(rows)>1000:raise BrokerError('invalid stream depth')
                seen=set()
                for pair in rows:
                    if not isinstance(pair,list) or len(pair)!=2 or any(not isinstance(x,str) for x in pair):raise BrokerError('invalid stream level')
                    p,q=pair;price=number(p);qty=number(q)
                    if price<=0 or qty<0 or qty!=qty.to_integral_value() or price in seen:raise BrokerError('invalid stream size')
                    seen.add(price)
                    if qty==0:sides[side].pop(price,None)
                    else:sides[side][price]=(p,q)
            if any(len(s)>5000 for s in sides.values()):raise BrokerError('book capacity')
            if not sides['a'] or not sides['b'] or max(sides['b'])>=min(sides['a']):raise BrokerError('empty or crossed stream book')
            if type(msg.get('cs')) is not int or msg['cs']!=self.checksum(sides):raise BrokerError('checksum mismatch')
            self.sides=sides;self.seq=msg['seq'];self.timestamp=msg['ts'];self.last=payload;return True
        except Exception:
            self.invalidate();raise

class Tests(unittest.TestCase):
    symbol='C-BTC-100-091226';stamp=1796578000000000
    def product(self):return dict(symbol=self.symbol,id=1,contract_type='call_options',notional_type='vanilla',contract_unit_currency='BTC',quoting_asset={'symbol':'USD'},settling_asset={'symbol':'USD'},settlement_time='2026-12-09T12:00:00Z',contract_value='.001',tick_size='.5',strike_price='100',state='live',trading_status='operational')
    def book(self):return dict(symbol=self.symbol,last_updated_at=self.stamp,buy=[dict(price='10',size=2)],sell=[dict(price='11',size=1),dict(price='12',size=3)])
    def check(self,b=None,p=None,**kw):
        args=dict(product=self.product() if p is None else p,book=self.book() if b is None else b,symbol=self.symbol,received=self.stamp/1e6+.1,side='buy',size=2,limit='11')
        args.update(kw);return rest_book(**args)
    def test_depth_failure(self):self.assertFalse(self.check()['observed_depth_sufficient'])
    def test_depth_limit(self):self.assertTrue(self.check(limit='12')['observed_depth_sufficient'])
    def test_sell_depth(self):self.assertTrue(self.check(side='sell',limit='10')['observed_depth_sufficient'])
    def test_stale_future_units(self):
        for t in (self.stamp-6_000_000,self.stamp+1_000_000,self.stamp//1000,True):
            b=self.book();b['last_updated_at']=t
            with self.assertRaises(BrokerError):self.check(b)
    def test_wrong_environment_capture(self):
        with self.assertRaises(BrokerError):capture('live_credentials','products',self.symbol)
    def test_units(self):
        p=self.product();p['quoting_asset']={'symbol':'BTC'}
        with self.assertRaises(BrokerError):self.check(p=p)
    def test_multiplier_tick(self):
        for key,value in [('contract_value','0'),('tick_size','0'),('strike_price','101')]:
            p=self.product();p[key]=value
            with self.assertRaises(BrokerError):self.check(p=p)
    def test_expiry_binding(self):
        p=self.product();p['settlement_time']='2026-12-10T12:00:00Z'
        with self.assertRaises(BrokerError):self.check(p=p)
    def test_crossed(self):
        b=self.book();b['buy'][0]['price']='12'
        with self.assertRaises(BrokerError):self.check(b)
    def test_inactive(self):
        p=self.product();p['trading_status']='halted';self.assertFalse(self.check(p=p)['structural_checks_passed'])
    def message(self,seq=1,action='snapshot'):
        sides={'a':{Decimal('11'):('11','2')},'b':{Decimal('10'):('10','3')}}
        return dict(type='ob_updates',sy=self.symbol,action=action,seq=seq,ts=self.stamp,a=[['11','2']],b=[['10','3']],cs=SequenceBook.checksum(sides))
    def test_snapshot_update_duplicate(self):
        b=SequenceBook(self.symbol);m=self.message();self.assertTrue(b.apply(m,self.stamp/1e6+.1));self.assertFalse(b.apply(m,self.stamp/1e6+.1))
        self.assertTrue(b.apply(self.message(2,'update'),self.stamp/1e6+.1))
    def test_sequence_gap(self):
        b=SequenceBook(self.symbol);b.apply(self.message(),self.stamp/1e6+.1)
        with self.assertRaises(BrokerError):b.apply(self.message(3,'update'),self.stamp/1e6+.1)
        self.assertIsNone(b.seq)
    def test_checksum_failure(self):
        b=SequenceBook(self.symbol);m=self.message();m['cs']+=1
        with self.assertRaises(BrokerError):b.apply(m,self.stamp/1e6+.1)
        self.assertIsNone(b.seq)
    def test_disconnect_requires_snapshot(self):
        b=SequenceBook(self.symbol);b.apply(self.message(),self.stamp/1e6+.1);b.invalidate()
        with self.assertRaises(BrokerError):b.apply(self.message(2,'update'),self.stamp/1e6+.1)
    def test_captured_rest_responses(self):
        folder=pathlib.Path(__file__).parent/'fixtures'/'public'
        paths=[p for p in folder.glob('*.json') if not p.name.endswith('-ws.json')]
        self.assertEqual(len(paths),4)
        for path in paths:
            d=json.loads(path.read_text());cs=d['captures'];p=cs['products']['response']['result'];b=cs['l2orderbook']['response']['result']
            self.assertTrue(cs['products']['url'].startswith(BASES[d['environment']]+'/v2/products/'))
            self.assertGreater(number(product_spec(p,d['symbol'])['multiplier']),0)
            args=(p,b,d['symbol'],cs['l2orderbook']['received_at'],'buy',1,b['sell'][0]['price'])
            if d['environment']=='demo':
                with self.assertRaises(BrokerError):rest_book(*args)
            else:self.assertTrue(rest_book(*args)['structural_checks_passed'])
    def test_captured_ws_checksum_sequences(self):
        for path in (pathlib.Path(__file__).parent/'fixtures'/'public').glob('*-ws.json'):
            d=json.loads(path.read_text());b=SequenceBook(d['symbol']);checked=0
            for r in d['records']:
                m=r['message']
                if m.get('type')!='ob_updates':continue
                # Historical fixture integrity only: do not promote freshness.
                b.apply(m,m['ts']/1e6+.001);checked+=1
            self.assertGreater(checked,0)
    def test_captured_stale_demo_stream(self):
        p=pathlib.Path(__file__).parent/'fixtures'/'public'/'demo-ws.json'
        d=json.loads(p.read_text());b=SequenceBook(d['symbol'])
        r=next(r for r in d['records'] if r['message'].get('type')=='ob_updates')
        with self.assertRaises(BrokerError):b.apply(r['message'],r['received_at'])
        self.assertIsNone(b.seq)
    def test_documented_checksum(self):
        sides={'a':{Decimal('100.00'):('100.00','23'),Decimal('100.05'):('100.05','34')},'b':{Decimal('99.04'):('99.04','87'),Decimal('98.65'):('98.65','102'),Decimal('98.30'):('98.30','16')}}
        self.assertEqual(SequenceBook.checksum(sides),zlib.crc32(b'100.00:23,100.05:34|99.04:87,98.65:102,98.30:16') & 0xffffffff)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if not a.self_test:p.error('use the bounded public capture API or offline self-tests')
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
