"""Offline portfolio recovery validation. Never adopts positions or transmits.

Reuses the synthetic execution journal and independently supplied exchange-like
position observations. Matching fixtures are not evidence of real execution.
"""
import argparse, json, pathlib, sqlite3, tempfile, unittest
from execution_sim import Journal, Plan, fill, canonical, connection
from strategies import Leg
from demo_broker import BrokerError, number
from commission_close import fill_proof


def reconcile(journal, account, product_ids, snapshot, now, expiry, unresolved=()):
    base=dict(synthetic=True, execution_enabled=False, automatic_adoption=False,
              automatic_retry=False, real_exchange_recovery_verified=False)
    reasons=[]
    if not account.isdigit() or not account.endswith('4574') or snapshot.get('account')!=account:
        raise BrokerError('account mismatch')
    if type(now) is not int or type(expiry) is not int:raise BrokerError('invalid clock')
    if len(product_ids)!=len(journal.plan.legs) or len(set(product_ids))!=len(product_ids) or any(type(p) is not int or p<=0 for p in product_ids):
        raise BrokerError('invalid product binding')
    if type(snapshot.get('ended')) is not int or not 0<=now-snapshot['ended']<=30:
        reasons.append('stale_or_unavailable_account')
    if type(snapshot.get('open_count')) is not int or snapshot['open_count']<0:raise BrokerError('invalid order count')
    if snapshot['open_count']:reasons.append('pending_orders')
    if unresolved:reasons.append('unknown_acknowledgement')
    if now>=expiry:reasons.append('settlement_reconciliation_required')
    try:
        state=journal.recover()
    except (ValueError,KeyError,TypeError,sqlite3.Error):
        return dict(base,status='review_required',reasons=['journal_integrity_failure'])
    expected={str(p):q if l.qty>0 else -q for p,q,l in zip(product_ids,state['remaining'],journal.plan.legs) if q}
    actual=snapshot.get('positions')
    if not isinstance(actual,dict) or any(not isinstance(k,str) or not k.isdigit() or type(v) is not int or not v for k,v in actual.items()):
        raise BrokerError('invalid independent positions')
    if actual!=expected:reasons.append('position_mismatch')
    if snapshot.get('fill_history_complete') is not True:reasons.append('fill_history_incomplete')
    return dict(base,status='review_required' if reasons else 'fixture_reconciled',
                reasons=reasons,phase=state['phase'],expected_positions=expected,
                closed=state['phase']=='closed' and not reasons and not actual)


def close_evidence(account, body, receipt, symbol, snapshot, now):
    """A terminal cancellation is not closure. Fill history must prove reduction."""
    base=dict(execution_enabled=False,automatic_retry=False,closed=False)
    if snapshot.get('account')!=account:raise BrokerError('account mismatch')
    if type(snapshot.get('ended')) is not int or type(now) is not int or not 0<=now-snapshot['ended']<=30:
        return dict(base,status='stale_account_snapshot',review_required=True)
    if snapshot.get('fill_history_complete') is not True:
        return dict(base,status='incomplete_fill_history',review_required=True)
    positions=snapshot.get('positions');orders=snapshot.get('open_count')
    if (not isinstance(positions,dict) or any(not isinstance(k,str) or not k.isdigit() or type(v) is not int or not v for k,v in positions.items())
        or type(orders) is not int or orders<0):
        return dict(base,status='incomplete_position_observation',review_required=True)
    if body.get('reduce_only') is not True:raise BrokerError('reduce-only close required')
    if not receipt or receipt.get('terminal') is not True:
        return dict(base,status='unknown_or_open_order',review_required=True)
    try:proof=fill_proof(receipt,body,symbol,snapshot['fills'],account)
    except (BrokerError,KeyError,TypeError):
        return dict(base,status='awaiting_independent_fills',review_required=True)
    if snapshot.get('open_count') or snapshot.get('positions'):
        return dict(base,status='unfilled_close' if proof['quantity']==0 else 'remaining_or_external_position',
                    independent_filled=proof['quantity'],review_required=True)
    if proof['quantity']!=body['size']:
        return dict(base,status='external_or_settlement_review_required',review_required=True)
    return dict(base,closed=True,status='fill_and_flat_reconciled',review_required=False)


class Tests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.path=pathlib.Path(self.d.name)/'sim.sqlite'
        self.plan=Plan('BTC','091226',(Leg('C',100,2,5),Leg('C',110,-2,2)))
        self.j=Journal(self.path,self.plan)
    def check(self,pos,**kw):
        s=dict(account='1234574',ended=100,positions=pos,open_count=0,fill_history_complete=True)
        s.update(kw.pop('snapshot',{}))
        return reconcile(self.j,'1234574',[1,2],s,kw.pop('now',100),kw.pop('expiry',200),**kw)
    def active(self):
        self.j.append(fill('a','open_fill',0,2));self.j.append(fill('b','open_fill',1,2))
    def test_restart_opening_partial(self):
        self.j.append(fill('a','open_fill',0,1));self.j=Journal(self.path,self.plan)
        r=self.check({'1':1});self.assertEqual(r['phase'],'opening_longs');self.assertFalse(r['closed'])
    def test_restart_active(self):
        self.active();self.j=Journal(self.path,self.plan)
        self.assertEqual(self.check({'1':2,'2':-2})['status'],'fixture_reconciled')
    def test_restart_closing_partial(self):
        self.active();self.j.append(dict(id='c',kind='request_close'));self.j.append(fill('d','close_fill',1,1))
        self.j=Journal(self.path,self.plan)
        self.assertEqual(self.check({'1':2,'2':-1})['phase'],'closing_shorts')
    def test_duplicate_replay(self):
        e=fill('a','open_fill',0,1);s=self.j.append(e);self.assertEqual(self.j.append(e),s)
    def test_external_position(self):
        self.assertIn('position_mismatch',self.check({'999':1})['reasons'])
    def test_unknown_ack(self):
        self.assertFalse(self.check({},unresolved=['request-1'])['closed'])
    def test_network_loss(self):
        self.assertIn('stale_or_unavailable_account',self.check({},now=131)['reasons'])
    def test_expiry_downtime(self):
        self.assertIn('settlement_reconciliation_required',self.check({},expiry=99)['reasons'])
    def test_pending(self):
        self.assertIn('pending_orders',self.check({},snapshot={'open_count':1})['reasons'])
    def test_delayed_history(self):
        self.assertIn('fill_history_incomplete',self.check({},snapshot={'fill_history_complete':False})['reasons'])
    def test_corrupt_valid_json(self):
        self.j.append(fill('a','open_fill',0,1))
        with connection(self.path) as db:
            db.execute('UPDATE sim_receipts SET payload=?',(canonical(fill('a','open_fill',0,2)),))
        self.assertEqual(self.check({'1':1})['reasons'],['journal_integrity_failure'])
    def test_deleted_tail(self):
        self.j.append(fill('a','open_fill',0,1))
        with connection(self.path) as db:db.execute('DELETE FROM sim_receipts')
        self.assertEqual(self.check({})['reasons'],['journal_integrity_failure'])
    def test_transaction_interruption(self):
        with connection(self.path) as db:
            db.execute('BEGIN IMMEDIATE');self.j._insert(db,fill('a','open_fill',0,1));db.rollback()
        self.assertEqual(self.j.recover()['receipt_count'],0)
    def test_closed_requires_reconciliation(self):
        self.active();self.j.append(dict(id='c',kind='request_close'))
        self.j.append(fill('d','close_fill',1,2));self.j.append(fill('e','close_fill',0,2))
        self.assertTrue(self.check({})['closed']);self.assertFalse(self.check({'1':1})['closed'])
    def test_wrong_account(self):
        with self.assertRaises(BrokerError):self.check({},snapshot={'account':'9994574'})
    def close_fixture(self,qty=0):
        body=dict(product_id=1,side='sell',size=2,limit_price='9',reduce_only=True)
        receipt=dict(terminal=True,order_id=11,reported_filled=qty,average_fill_price='10' if qty else None)
        f=dict(id='f1',order_id='11',product_id='1',symbol='C-BTC-100-091226',side='sell',size=qty,price='10',commission='.01',type='normal',settling_asset='USD')
        snap=dict(account='1234574',ended=100,fill_history_complete=True,positions={'1':2-qty} if qty<2 else {},open_count=0,fills={'f1':f} if qty else {})
        return body,receipt,snap
    def closing(self,body,receipt,snap):return close_evidence('1234574',body,receipt,'C-BTC-100-091226',snap,100)
    def test_unfilled_ioc(self):
        b,r,s=self.close_fixture();self.assertEqual(self.closing(b,r,s)['status'],'unfilled_close')
    def test_partial_close(self):
        b,r,s=self.close_fixture(1);self.assertFalse(self.closing(b,r,s)['closed'])
    def test_unknown_timeout_rejection(self):
        b,r,s=self.close_fixture()
        for receipt in (None,dict(terminal=False)):
            self.assertEqual(self.closing(b,receipt,s)['status'],'unknown_or_open_order')
    def test_delayed_fill_receipt(self):
        b,r,s=self.close_fixture(2);s['fills']={}
        self.assertFalse(self.closing(b,r,s)['closed'])
    def test_manual_close_not_owned(self):
        b,r,s=self.close_fixture();s['positions']={}
        self.assertEqual(self.closing(b,r,s)['status'],'external_or_settlement_review_required')
    def test_duplicate_fill_identity(self):
        b,r,s=self.close_fixture(1);s['fills']['duplicate']=dict(s['fills']['f1'])
        r['reported_filled']=2;s['positions']={}
        self.assertEqual(self.closing(b,r,s)['status'],'awaiting_independent_fills')
    def test_stale_close_account(self):
        b,r,s=self.close_fixture(2);s['ended']=1
        self.assertFalse(self.closing(b,r,s)['closed'])
    def test_full_close(self):
        b,r,s=self.close_fixture(2);self.assertTrue(self.closing(b,r,s)['closed'])


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');a=p.parse_args()
    if not a.self_test:p.error('offline validation only')
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
