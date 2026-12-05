from decimal import Decimal as D
from datetime import datetime, timezone, timedelta
import json
START=1796063400
MULT=D('0.001')
IST=timezone(timedelta(hours=5,minutes=30))
def ts(s): return datetime.fromisoformat(s.replace('Z','+00:00')).timestamp()
def text(d): return format(d,'f')
def finish(episodes,method,excluded):
    episodes.sort(key=lambda x:x['closed'])
    nets=[D(x['net_before_funding']) for x in episodes]
    wins=[x for x in nets if x>0]; losses=[x for x in nets if x<0]
    total=D(0); peak=D(0); dd=D(0); daily={}
    for e,n in zip(episodes,nets):
        total+=n; peak=max(peak,total); dd=max(dd,peak-total)
        day=datetime.fromtimestamp(e['closed'],IST).date().isoformat()
        r=daily.setdefault(day,{'date':day,'trades':0,'net':D(0)})
        r['trades']+=1;r['net']+=n
    return {'basis':method,'closed_count':len(nets),'wins':len(wins),'losses':len(losses),'breakeven':len(nets)-len(wins)-len(losses),'win_rate_pct':text(D(len(wins))*100/len(nets)) if nets else None,'gross_pnl':text(sum((D(e['gross_pnl']) for e in episodes),D(0))) if nets else None,'fees':text(sum((D(e['fees']) for e in episodes),D(0))) if nets else None,'net_before_funding':text(total) if nets else None,'profit_factor':text(sum(wins,D(0))/-sum(losses,D(0))) if losses else None,'closed_pnl_drawdown':text(dd) if nets else None,'daily':[dict(r,net=text(r['net'])) for r in daily.values()],'episodes':episodes,'excluded_sequences':excluded,'funding_reconciled':False,'wallet_ledger_reconciled':False}
def episode(opened,closed,side,qty,gross,fees,entry,exit_reason):
    return {'opened':opened,'closed':closed,'direction':'LONG' if side=='buy' else 'SHORT','quantity':text(qty),'entry_price':text(entry),'gross_pnl':text(gross),'fees':text(fees),'net_before_funding':text(gross-fees),'carry_in':opened<START,'exit_reason':exit_reason}
def btc(c):
    rows=c.execute('select f.filled_at_us,f.payload,b.payload from broker_fills f left join broker_order_history b on b.id=f.order_id order by f.filled_at_us').fetchall()
    episodes=[]; active=None; excluded=0
    for stamp,p,o in rows:
        f=json.loads(p); o=json.loads(o) if o else {}
        if f.get('symbol')!='BTCUSD' or f.get('settlement')!='USD' or o.get('symbol')!='BTCUSD' or type(o.get('reduce_only')) is not bool:
            active=None;excluded+=1;continue
        t=stamp/1e6; q=D(str(f['quantity'])); price=D(str(f['price'])); fee=D(str(f['commission_usd'])); side=f['side']
        if not o['reduce_only']:
            if active is not None: excluded+=1
            active=(t,side,q,price,fee); continue
        if active is None: continue
        t0,s,q0,p0,fee0=active; active=None
        if q!=q0 or s==side:
            excluded+=1;continue
        if t>=START:
            gross=(price-p0)*q*MULT*(1 if s=='buy' else -1)
            episodes.append(episode(t0,t,s,q,gross,fee0+fee,p0,o.get('kind') or 'reduce-only close'))
    return finish(episodes,'Matched BTC entry/exit fills and order flags; verified 0.001 contract multiplier; not exchange ledger reconciliation',excluded)
def gold(e):
    rows=sorted({str(f['id']):f for f in e['fills'] if f.get('id') is not None and f.get('product_symbol')=='XAUTUSD'}.values(),key=lambda f:(ts(f['created_at']),str(f['id'])))
    active=None; anchored=False; excluded=0; episodes=[]
    for f in rows:
        t=ts(f['created_at']); pos=f.get('new_position') or {}; size=pos.get('size'); side=f.get('side')
        if size is None or f.get('settling_asset_symbol')!='USD' or side not in ('buy','sell'):
            anchored=False;active=None;continue
        q=D(str(f['size'])); price=D(str(f['price'])); fee=D(str(f['commission'])); new=D(str(size)); signed=q if side=='buy' else -q
        if active is None:
            if anchored and new==signed and new!=0:
                active={'opened':t,'side':side,'qty':q,'entry':price,'remaining':new,'fees':fee,'gross':D(0)}
            anchored=new==0 and f.get('position_flat_after_fill') is True
            continue
        a=active
        if new!=a['remaining']+signed or side==a['side'] or abs(new)>abs(a['remaining']) or (new and new*a['remaining']<0):
            if t>=START:excluded+=1
            active=None;anchored=new==0 and f.get('position_flat_after_fill') is True;continue
        a['fees']+=fee;a['gross']+=(price-a['entry'])*q*MULT*(1 if a['side']=='buy' else -1);a['remaining']=new
        if new==0:
            active=None;anchored=f.get('position_flat_after_fill') is True
            if t<START:continue
            if not anchored or pos.get('realized_pnl') is None or pos.get('total_commission_paid') is None:
                excluded+=1;continue
            gross=D(str(pos['realized_pnl'])); fees=D(str(pos['total_commission_paid']))
            if abs(gross-a['gross'])>D('0.000001') or abs(fees-a['fees'])>D('0.000001'):
                excluded+=1;continue
            episodes.append(episode(a['opened'],t,a['side'],a['qty'],gross,fees,a['entry'],'Exchange flat-position record'))
    return finish(episodes,'Gold flat-to-flat fills cross-checked against exchange-reported realised P&L and cumulative commissions; bounded journal, not wallet ledger',excluded)
