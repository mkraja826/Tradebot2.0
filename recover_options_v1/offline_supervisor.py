"""Offline lifecycle coordinator; no transport, credentials or network calls.

Only explicit fixture acknowledgements and independently supplied fixture fill
history may advance the simulation. This is NOT an exchange supervisor.
"""
import argparse, contextlib, datetime, hashlib, json, math, pathlib, sqlite3, tempfile
from execution_sim import Journal, Plan, connection, canonical, fill
from bundle_preview import bindings, next_preview
from exit_orchestration import decide_in_transaction
from order_transport import ack
from commission_close import fill_proof
from demo_broker import BrokerError, number
from portfolio_stress import expiry_bound


class OfflineSupervisor:
    def __init__(self,path,plan,account,product_ids,expiry):
        if not isinstance(account,str) or not account.isdigit() or not account.endswith('4574'):
            raise ValueError('fixture account identity')
        if (len(product_ids)!=len(plan.legs) or any(type(p) is not int or p<=0 for p in product_ids)
            or len(set(product_ids))!=len(product_ids)):
            raise ValueError('product identity')
        if type(expiry) is not int or datetime.datetime.fromtimestamp(expiry,datetime.timezone.utc).strftime('%d%m%y')!=plan.expiry:
            raise ValueError('expiry identity')
        path=pathlib.Path(path)
        if path.is_symlink():raise ValueError('simulation path must not be a symlink')
        if path.exists():
            with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if tables-{'plan_identity','sim_receipts','sim_hashes','sim_head','exit_state','offline_control','offline_requests','offline_owned_fills'}:
                raise ValueError('foreign database; no migration or adoption')
        self.account=account;self.ids=tuple(product_ids);self.expiry=expiry
        self.journal=Journal(path,plan)
        with connection(path) as db:
            db.execute('BEGIN IMMEDIATE')
            exists=db.execute("SELECT count(*) FROM sqlite_master WHERE name='offline_control'").fetchone()[0]
            if not exists and self.journal._replay(db).events:
                raise ValueError('unowned simulation journal; adoption prohibited')
            db.execute('CREATE TABLE IF NOT EXISTS offline_control(id INTEGER PRIMARY KEY CHECK(id=1),identity TEXT NOT NULL,review TEXT,last_time INTEGER NOT NULL,requests_count INTEGER NOT NULL)')
            identity=canonical([account,self.journal.digest,self.ids,expiry,'offline_only_v1'])
            db.execute('INSERT OR IGNORE INTO offline_control VALUES(1,?,NULL,0,0)',(identity,))
            if db.execute('SELECT identity FROM offline_control WHERE id=1').fetchone()!=(identity,):
                raise ValueError('supervisor identity mismatch')
            db.execute('CREATE TABLE IF NOT EXISTS offline_requests(client_id TEXT PRIMARY KEY,leg INTEGER NOT NULL,kind TEXT NOT NULL,symbol TEXT NOT NULL,body TEXT NOT NULL,status TEXT NOT NULL,receipt TEXT,proof TEXT,order_id INTEGER UNIQUE)')
            db.execute('CREATE TABLE IF NOT EXISTS offline_owned_fills(fill_id TEXT PRIMARY KEY,event_id TEXT UNIQUE NOT NULL,payload TEXT NOT NULL,client_id TEXT NOT NULL)')

    def _snapshot(self,snapshot,now):
        if type(now) is not int or now<=0 or not isinstance(snapshot,dict):raise ValueError('fixture snapshot required')
        if snapshot.get('account')!=self.account:raise ValueError('account mismatch')
        ended=snapshot.get('ended');positions=snapshot.get('positions');orders=snapshot.get('open_count')
        if type(ended) is not int or not 0<=now-ended<=30:raise ValueError('stale account observation')
        if (not isinstance(positions,dict) or any(not isinstance(p,str) or not p.isdigit() or type(q) is not int or not q for p,q in positions.items())
            or type(orders) is not int or orders<0 or snapshot.get('fill_history_complete') is not True):
            raise ValueError('incomplete independent observation')
        if now>=self.expiry:raise ValueError('settlement reconciliation required')

    def _state(self,db,now):
        review,last,count=db.execute('SELECT review,last_time,requests_count FROM offline_control WHERE id=1').fetchone()
        if count!=db.execute('SELECT count(*) FROM offline_requests').fetchone()[0] or not 0<=count<=10000:raise ValueError('request fence integrity failure')
        if now<last:raise ValueError('observation time regression')
        sim=self.journal._replay(db)
        owned=dict(db.execute('SELECT event_id,payload FROM offline_owned_fills'))
        actual={k:v for k,v in sim.events.items() if json.loads(v)['kind'] in ('open_fill','close_fill')}
        if actual!=owned:raise ValueError('journal fill ownership mismatch')
        for cid,leg,kind,symbol,encoded,status,raw_receipt,raw_proof,oid in db.execute('SELECT * FROM offline_requests'):
            body=json.loads(encoded)
            if (type(leg) is not int or not 0<=leg<len(sim.plan.legs) or kind not in ('open_fill','close_fill') or status not in ('reserved','awaiting_evidence','settled')
                or body.get('client_order_id')!=cid or body.get('product_id')!=self.ids[leg]):raise ValueError('request binding integrity failure')
            if status!='settled':
                if db.execute('SELECT count(*) FROM offline_owned_fills WHERE client_id=?',(cid,)).fetchone()[0]:raise ValueError('unsettled request owns fills')
                continue
            receipt=json.loads(raw_receipt);proof_rows=json.loads(raw_proof)
            if not isinstance(proof_rows,list) or len({f['id'] for f in proof_rows})!=len(proof_rows):raise ValueError('proof identity integrity')
            proof=fill_proof(receipt,body,symbol,{f['id']:f for f in proof_rows},self.account)
            if receipt['order_id']!=oid:raise ValueError('order identity integrity')
            owned_ids={f[0] for f in db.execute('SELECT fill_id FROM offline_owned_fills WHERE client_id=?',(cid,))}
            if owned_ids!=set(proof['fill_ids']):raise ValueError('independent proof ownership integrity')
            for f in proof_rows:
                eid='fixture-fill-'+hashlib.sha256(canonical([self.account,f['id']]).encode()).hexdigest()
                expected=canonical(fill(eid,kind,leg,f['size'],float(number(f['price'])),float(number(f['commission']))))
                if owned.get(eid)!=expected:raise ValueError('independent proof economics integrity')
        if db.execute('SELECT count(*) FROM offline_owned_fills f LEFT JOIN offline_requests r ON f.client_id=r.client_id WHERE r.client_id IS NULL').fetchone()[0]:
            raise ValueError('orphaned fill ownership')
        db.execute('UPDATE offline_control SET last_time=? WHERE id=1',(now,))
        return sim,review

    def _matches(self,sim,snapshot):
        expected={str(p):q if l.qty>0 else -q for p,q,l in zip(self.ids,sim.remaining,sim.plan.legs) if q}
        return snapshot['positions']==expected and snapshot['open_count']==0

    @staticmethod
    def _result(action,sim=None,**extra):
        return dict(mode='offline_fixture_supervisor',action=action,synthetic=True,
            execution_enabled=False,autonomous_ready=False,actual_fills_verified=False,
            actual_exchange_margin_verified=False,automatic_adoption=False,automatic_retry=False,
            closed=action=='fixture_closed',phase=sim.phase() if sim else None,**extra)

    def tick(self,snapshot,products,quotes,now,exit_fee_reserve=0.):
        self._snapshot(snapshot,now)
        with connection(self.journal.path) as db:
            db.execute('BEGIN IMMEDIATE');sim,review=self._state(db,now)
            if review:return self._result('review_required',sim,reason=review)
            if db.execute("SELECT count(*) FROM offline_requests WHERE status!='settled'").fetchone()[0]:
                return self._result('awaiting_independent_evidence',sim)
            if not self._matches(sim,snapshot):
                db.execute("UPDATE offline_control SET review='unexpected_position_or_order' WHERE id=1")
                return self._result('review_required',sim,reason='unexpected_position_or_order')
            if sim.phase()=='closed':return self._result('fixture_closed',sim)
            bound=bindings(sim.plan,products,now)
            if tuple(p['id'] for _,p in bound)!=self.ids:raise ValueError('product binding changed')
            if any(int(datetime.datetime.fromisoformat(p['settlement_time'].replace('Z','+00:00')).timestamp())!=self.expiry for _,p in bound):
                raise ValueError('settlement binding changed')
            for symbol,_ in bound:
                q=quotes.get(symbol,{});t=q.get('quote_timestamp');received=q.get('received_at')
                if any(type(x) not in (int,float) or not math.isfinite(x) or not 0<=now-x<=30 for x in (t,received)):
                    return self._result('waiting_for_quotes',sim)
            if sim.phase() in ('active','closing_shorts','closing_longs'):
                decision=decide_in_transaction(self.journal,products,quotes,now,exit_fee_reserve,db,synthetic_metadata_verified=True)
                sim=self.journal._replay(db)
                if decision['action']!='exit_preview':return self._result(decision['action'],sim,diagnostic=decision)
            else:decision=None
            count=db.execute('SELECT requests_count FROM offline_control WHERE id=1').fetchone()[0]
            if count>=10000:raise ValueError('fixture request capacity')
            proposal=next_preview(sim.plan,sim.snapshot(),products,quotes,now,self.journal.digest+'/offline/'+str(count))
            if proposal is None:raise ValueError('missing fixture proposal')
            body=proposal['body'];kind='close_fill' if body['reduce_only'] else 'open_fill'
            db.execute("INSERT INTO offline_requests VALUES(?,?,?,?,?,'reserved',NULL,NULL,NULL)",
                (body['client_order_id'],proposal['leg'],kind,proposal['symbol'],canonical(body)))
            db.execute('UPDATE offline_control SET requests_count=requests_count+1 WHERE id=1')
            return self._result('preview_reserved',sim,preview=proposal,diagnostic=decision,
                residual_expiry_loss_excluding_future_fees=expiry_bound(sim.plan.legs,sim.remaining,sim.cash))

    def observe(self,client_id,response,snapshot,now):
        """No submission: reconcile an explicitly supplied artificial response."""
        self._snapshot(snapshot,now)
        with connection(self.journal.path) as db:
            db.execute('BEGIN IMMEDIATE');sim,review=self._state(db,now)
            if review:return self._result('review_required',sim,reason=review)
            row=db.execute('SELECT leg,kind,symbol,body,status,receipt,proof FROM offline_requests WHERE client_id=?',(client_id,)).fetchone()
            if row is None:raise ValueError('unregistered fixture request')
            leg,kind,symbol,encoded,status,prior_receipt,prior_proof=row;body=json.loads(encoded)
            try:
                receipt=ack(response,body,self.account)
            except (BrokerError,KeyError,TypeError,ValueError):
                if status=='settled':raise ValueError('settled receipt cannot become unknown')
                db.execute("UPDATE offline_requests SET status='awaiting_evidence' WHERE client_id=?",(client_id,))
                return self._result('awaiting_independent_evidence',sim)
            if (receipt['state']=='closed' and receipt['reported_filled']!=body['size']):raise ValueError('closed order has residual quantity')
            encoded_receipt=canonical(receipt)
            if prior_receipt is not None and prior_receipt!=encoded_receipt:raise ValueError('conflicting fixture receipt')
            if not receipt['terminal']:
                return self._result('awaiting_independent_evidence',sim)
            try:
                fs=snapshot['fills'];proof=fill_proof(receipt,body,symbol,fs,self.account)
                matched=[fs[k] for k in proof['fill_ids']]
                if any(f.get('id')!=k for k,f in fs.items()):raise ValueError('fill map identity')
                if any(type(f.get('created_at')) not in (int,float) or not math.isfinite(f['created_at']) or f['created_at']>snapshot['ended'] for f in matched):raise ValueError('fill timestamp')
                proof_text=canonical(matched)
            except (BrokerError,KeyError,TypeError,ValueError):
                if status=='settled':raise ValueError('settled independent evidence cannot disappear')
                db.execute("UPDATE offline_requests SET status='awaiting_evidence',receipt=?,order_id=? WHERE client_id=?",(encoded_receipt,receipt['order_id'],client_id))
                return self._result('awaiting_independent_evidence',sim)
            if status=='settled':
                if prior_proof!=proof_text:raise ValueError('conflicting independent fills')
                return self._result('duplicate_fixture_receipt',sim)
            db.execute('SAVEPOINT verified_fills')
            for f in matched:
                eid='fixture-fill-'+hashlib.sha256(canonical([self.account,f['id']]).encode()).hexdigest()
                event=fill(eid,kind,leg,f['size'],float(number(f['price'])),float(number(f['commission'])))
                if db.execute('SELECT count(*) FROM offline_owned_fills WHERE fill_id=?',(f['id'],)).fetchone()[0]:raise ValueError('fill already owned by another request')
                sim.apply(event);self.journal._insert(db,event)
                db.execute('INSERT INTO offline_owned_fills VALUES(?,?,?,?)',(f['id'],eid,canonical(event),client_id))
            if not self._matches(sim,snapshot):
                db.execute('ROLLBACK TO verified_fills');db.execute('RELEASE verified_fills')
                db.execute("UPDATE offline_control SET review='independent_position_mismatch' WHERE id=1")
                return self._result('review_required',self.journal._replay(db),reason='independent_position_mismatch')
            db.execute('RELEASE verified_fills')
            db.execute("UPDATE offline_requests SET status='settled',receipt=?,proof=?,order_id=? WHERE client_id=?",(encoded_receipt,proof_text,receipt['order_id'],client_id))
            if proof['quantity']==0:
                db.execute("UPDATE offline_control SET review='terminal_zero_fill_requires_review' WHERE id=1")
                return self._result('review_required',sim,reason='terminal_zero_fill_requires_review')
            return self._result('fixture_receipt_reconciled',sim)


def run():
    """Exercise existing sixteen recipes, without market or account access."""
    from unified_simulation import fixture,market_fixture,NOW,EXPIRY,ASSETS
    from strategies import candidates,Leg
    from dataclasses import replace
    results=[]
    expiry=int(datetime.datetime.fromisoformat('2026-12-07T12:00:00+00:00').timestamp())
    with tempfile.TemporaryDirectory(prefix='options-offline-supervisor-') as temp:
        for asset in ASSETS:
            rows,_=fixture(asset)
            for c in candidates(rows,NOW):
                plan=Plan(asset,EXPIRY,tuple(replace(Leg(**l),qty=2*l['qty']) for l in c['legs']))
                products,quotes=market_fixture(plan,NOW);path=pathlib.Path(temp)/(asset+'-'+c['strategy']+'.sqlite')
                ids=[p['id'] for p in products.values()];account='1234574';s=OfflineSupervisor(path,plan,account,ids,expiry)
                positions={};fills={};steps=0;now=NOW
                for _ in range(32):
                    snapshot=dict(account=account,ended=now,positions=dict(positions),open_count=0,fill_history_complete=True,fills=dict(fills))
                    products,quotes=market_fixture(plan,now)
                    action=s.tick(snapshot,products,quotes,now,.001)
                    if action['action']=='fixture_closed':break
                    if action['action']=='monitor':now=expiry-1800;continue
                    if action['action']!='preview_reserved':raise ValueError('fixture supervisor stopped')
                    body=action['preview']['body'];pid=str(body['product_id']);qty=1
                    order_id=steps+1;fid='fill-'+str(order_id)
                    fills[fid]=dict(id=fid,order_id=str(order_id),product_id=pid,symbol=action['preview']['symbol'],side=body['side'],size=qty,price=body['limit_price'],commission='.001',type='normal',settling_asset='USD',created_at=now)
                    positions[pid]=positions.get(pid,0)+(qty if body['side']=='buy' else -qty)
                    if not positions[pid]:del positions[pid]
                    response=dict(success=True,result=dict(id=order_id,user_id=int(account),**{k:body[k] for k in ('product_id','side','size','client_order_id')},state='cancelled' if body['size']>qty else 'closed',unfilled_size=body['size']-qty,average_fill_price=body['limit_price']))
                    snapshot.update(positions=dict(positions),fills=dict(fills))
                    outcome=s.observe(body['client_order_id'],response,snapshot,now)
                    if outcome['action']!='fixture_receipt_reconciled':raise ValueError('fixture receipt failed')
                    s=OfflineSupervisor(path,plan,account,ids,expiry);steps+=1
                else:raise ValueError('fixture step bound')
                if not action['closed'] or positions:raise ValueError('false fixture close')
                results.append(dict(asset=asset,strategy=c['strategy'],partial_fill_steps=steps,closed=True))
    return dict(mode='offline_supervisor_integration',bundles=len(results),results=results,
                execution_enabled=False,autonomous_ready=False,actual_exchange_margin_verified=False)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');a=p.parse_args()
    if not a.run:p.error('offline disposable fixture run only')
    print(json.dumps(run(),allow_nan=False))
