import json,sqlite3,time,os,tempfile
from datetime import datetime
from pathlib import Path
from decimal import Decimal,InvalidOperation
import december_performance as perf
START=1796063400
BTC=Path('/var/lib/recover-btc-v3-commissioning')
GOLD=Path('/var/lib/recover-trading/gold-v2-mark-execution')
OUT=Path('/var/lib/recover-dashboard-current/current.json')
def db(p):
    c=sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=2)
    c.execute('PRAGMA query_only=ON')
    c.execute('BEGIN')
    return c
def num(x):
    try:
        d=Decimal(str(x))
        return str(d) if d.is_finite() and abs(d)<Decimal('1e20') else None
    except (InvalidOperation,ValueError,TypeError): return None
def stamp(x):
    try: return float(x) if isinstance(x,(int,float)) else datetime.fromisoformat(str(x).replace('Z','+00:00')).timestamp()
    except (ValueError,TypeError,OverflowError): return None
def short(x):
    return str(x)[:120] if x is not None else None
def fill(t,side,price,size,fee):
    if t is None or not START<=t<=time.time()+60 or side not in ('buy','sell'): return None
    p,q=num(price),num(size)
    if p is None or q is None or Decimal(p)<=0 or Decimal(q)<=0: return None
    return {'time':t,'side':side,'price':p,'quantity':q,'commission_usd':num(fee)}
def btc():
    h=json.loads((BTC/'health.json').read_text())
    with db(BTC/'btc_v3_demo_orders.sqlite3') as c:
        assert h.get('symbol')=='BTCUSD' and h.get('account_identity_verified') is True and h.get('gold_main_isolation_verified') is True
        assert c.execute('select count(*) from binding').fetchone()[0]==1
        def state(n):
            r=c.execute('select payload from recovery_state where name=?',(n,)).fetchone()
            return json.loads(r[0]) if r else {}
        history=state('broker_history')
        assert history.get('account_verified') is True
        rows=[]
        for t,p,o in c.execute('select f.filled_at_us,f.payload,b.payload from broker_fills f left join broker_order_history b on b.id=f.order_id where f.filled_at_us>=? order by f.filled_at_us',(START*1000000,)):
            d=json.loads(p); order=json.loads(o) if o else {}
            assert d.get('symbol')=='BTCUSD'
            r=fill(t/1e6,d.get('side'),d.get('price'),d.get('quantity'),d.get('commission_usd') if d.get('settlement')=='USD' else None)
            if r:
                import hashlib
                r['id']=hashlib.sha256(('BTCUSD:'+str(d['id'])).encode()).hexdigest()[:24]
                r['kind']='exit' if order.get('reduce_only') is True else 'entry' if order.get('reduce_only') is False else 'fill'
                rows.append(r)
        saved=state('position')
        assert saved is None or isinstance(saved,dict)
        pos=(saved or {}).get('position') or []
        assert isinstance(pos,list) and all(p.get('symbol')=='BTCUSD' for p in pos)
        positions=[{'quantity':num(p.get('size')),'entry_price':num(p.get('entry'))} for p in pos]
        consistent=len(positions)==h.get('position_count')
        performance=perf.btc(c)
        return {'performance':performance,'engine':'BTC V3.1','symbol':'BTCUSD','source':'Current BTC broker journal','observed_at':stamp(h.get('updated_at')) or stamp(h.get('observation_time')),'history_observed_at':stamp(history.get('observed_at')),'history_complete':history.get('complete') is True and history.get('collection_started_us',START*1000000+1)<=START*1000000,'status':short(h.get('engine_status')),'decision':short(h.get('decision')),'positions':positions if consistent else None,'position_count':h.get('position_count'),'open_order_count':h.get('open_order_count'),'protection':short(h.get('protection_status')),'fills':rows,'episodes':None,'pnl_status':'Fill-derived performance; wallet ledger pending'}
def gold():
    h=json.loads((GOLD/'mark_execution_status.json').read_text())
    assert h.get('symbol')=='XAUTUSD' and h.get('mode')=='demo_mark_execution'
    with db(GOLD/'episodes.sqlite') as c:
        owners=c.execute('select account_id from gold_v2_runtime_owner').fetchall()
        assert len(owners)==1
        owner=str(owners[0][0])
        seeds=c.execute('select client_id,seed from gold_v2_episodes').fetchall()
        assert all(str(json.loads(s).get('account_id'))==owner and json.loads(s).get('symbol')=='XAUTUSD' for _,s in seeds)
        latest=c.execute('select observed_at,evidence,result from gold_v2_episode_observations order by observed_at desc,rowid desc limit 1').fetchone()
        assert latest
        observed,evidence,result=latest; e=json.loads(evidence)
        snapshot=e.get('snapshot') or {}
        assert snapshot.get('symbol')=='XAUTUSD'
        rawpos=snapshot.get('positions') or []
        assert all(p.get('product_symbol')=='XAUTUSD' and str(p.get('user_id'))==owner for p in rawpos)
        rows=[]; seen=set()
        for d in e.get('fills') or []:
            if d.get('product_symbol')!='XAUTUSD': continue
            fid=d.get('id')
            if fid is None or str(fid) in seen: continue
            seen.add(str(fid))
            r=fill(stamp(d.get('created_at')),d.get('side'),d.get('price'),d.get('size'),d.get('commission') if d.get('settling_asset_symbol')=='USD' else None)
            if r:
                import hashlib
                r['id']=hashlib.sha256(('XAUTUSD:'+str(fid)).encode()).hexdigest()[:24]
                r['kind']='fill'
                n=num((d.get('new_position') or {}).get('size'))
                if n is not None:
                    after=Decimal(n); q=Decimal(r['quantity']); before=after-(q if r['side']=='buy' else -q)
                    if before==0 and after!=0: r['kind']='entry'
                    elif after==0 and before!=0: r['kind']='exit'
                    elif before*after<0: r['kind']='reversal'
                    elif abs(after)<abs(before): r['kind']='reduction'
                    elif abs(after)>abs(before): r['kind']='increase'
                rows.append(r)
        rows.sort(key=lambda r:r['time'])
        episodes=[]
        for cid,seed in seeds:
            s=json.loads(seed); t=stamp(s.get('signal_boundary'))
            if t is None or t<START: continue
            r=c.execute('select observed_at,result from gold_v2_episode_observations where client_id=? order by observed_at desc,rowid desc limit 1',(cid,)).fetchone()
            if r: episodes.append({'time':t,'side':short(s.get('side')),'status':short(json.loads(r[1]).get('status')),'observed_at':r[0]})
        view=json.loads(result).get('view') or {}
        legs=[{k:(num(v) if k=='trigger' else short(v)) for k,v in l.items() if k in ('type','trigger','side','reduce_only','matching_quantity','valid_trigger')} for l in view.get('legs') or []]
        performance=perf.gold(e)
        return {'performance':performance,'engine':'Gold V2','symbol':'XAUTUSD','source':'Current Gold execution episode journal','observed_at':stamp(h.get('timestamp')),'history_observed_at':observed,'history_complete':False,'status':short((h.get('controller') or {}).get('status')),'decision':short((h.get('controller') or {}).get('execution_status')),'positions':[{'quantity':num(p.get('size')),'entry_price':num(p.get('entry_price')),'mark_price':num(p.get('mark_price')),'unrealized_pnl':num(p.get('unrealized_pnl'))} for p in rawpos],'position_count':len(rawpos),'open_order_count':len(snapshot.get('active_orders') or []) if snapshot.get('active_orders_complete') else None,'protection':short(view.get('bracket_state')),'position_observed_at':stamp(snapshot.get('observed')),'legs':legs,'fills':rows,'episodes':episodes,'pnl_status':'Exchange fill cross-check; wallet ledger pending'}
def main():
    markets=[]
    for symbol,engine,reader in [('BTCUSD','BTC V3.1',btc),('XAUTUSD','Gold V2',gold)]:
        try: m=reader(); m['available']=True
        except Exception as e: m={'symbol':symbol,'engine':engine,'available':False,'error_type':type(e).__name__}
        markets.append(m)
    try:
        w=json.loads(Path('/var/lib/recover-dashboard-current/wallet.json').read_text())
        assert w.get('start_us')==START*1000000 and 0<=time.time()-w['generated']<=660
        for m in markets:
            m['wallet_report']={**w['markets'][m['symbol']],'generated':w['generated'],'start_us':w['start_us']}
    except (OSError,ValueError,KeyError,TypeError,AssertionError):
        for m in markets:m['wallet_report']={'status':'unavailable_or_stale'}
    import strategy_diagnostics
    for m in markets:m['strategy_diagnostics']=strategy_diagnostics.report(m['symbol'])
    data={'version':1,'start':START,'generated':int(time.time()),'execution_effect':'none','markets':markets}
    fd,path=tempfile.mkstemp(dir=OUT.parent)
    try:
        with os.fdopen(fd,'w') as f: json.dump(data,f,allow_nan=False)
        os.chmod(path,0o640); os.chown(path,0,OUT.parent.stat().st_gid); os.replace(path,OUT)
    finally:
        if os.path.exists(path): os.unlink(path)
if __name__=='__main__': main()
