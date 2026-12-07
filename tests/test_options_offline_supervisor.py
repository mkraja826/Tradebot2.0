"""Disposable offline fixtures only; no exchange transport or credentials."""
import copy
import datetime
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'recover_options_v1'))
from offline_supervisor import OfflineSupervisor,run
from execution_sim import Journal,Plan,connection,fill
from strategies import Leg
from unified_simulation import market_fixture,NOW,EXPIRY
from recovery_audit import close_evidence,reconcile


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.path=Path(self.d.name)/'disposable.sqlite';self.now=NOW
        self.expiry=int(datetime.datetime.fromisoformat('2026-12-07T12:00:00+00:00').timestamp())
        self.plan=Plan('BTC',EXPIRY,(Leg('C',100,2,5),Leg('C',110,-2,2)))
        self.s=OfflineSupervisor(self.path,self.plan,'1234574',[1,2],self.expiry)
        self.positions={};self.fills={};self.serial=0
    def restart(self):self.s=OfflineSupervisor(self.path,self.plan,'1234574',[1,2],self.expiry)
    def snapshot(self):return dict(account='1234574',ended=self.now,positions=dict(self.positions),open_count=0,fill_history_complete=True,fills=copy.deepcopy(self.fills))
    def tick(self,snapshot=None,quotes=None):
        products,qs=market_fixture(self.plan,self.now)
        return self.s.tick(self.snapshot() if snapshot is None else snapshot,products,qs if quotes is None else quotes,self.now,.1)
    def response(self,preview,quantity=None):
        b=preview['body'];self.serial+=1;qty=b['size'] if quantity is None else quantity
        return dict(success=True,result=dict(id=self.serial,user_id=1234574,
            **{k:b[k] for k in ('product_id','side','size','client_order_id')},
            state='closed' if qty==b['size'] else 'cancelled',unfilled_size=b['size']-qty,
            average_fill_price=b['limit_price'] if qty else None))
    def evidence(self,preview,response):
        b=preview['body'];r=response['result'];qty=b['size']-r['unfilled_size'];pid=str(b['product_id'])
        if qty:
            fid='fill-'+str(r['id'])
            self.fills[fid]=dict(id=fid,order_id=str(r['id']),product_id=pid,symbol=preview['symbol'],side=b['side'],size=qty,price=b['limit_price'],commission='.01',type='normal',settling_asset='USD',created_at=self.now)
            self.positions[pid]=self.positions.get(pid,0)+(qty if b['side']=='buy' else -qty)
            if not self.positions[pid]:del self.positions[pid]
        return self.snapshot()
    def settle(self,preview,quantity=None):
        response=self.response(preview,quantity);snapshot=self.evidence(preview,response)
        result=self.s.observe(preview['body']['client_order_id'],response,snapshot,self.now)
        return result,response,snapshot
    def active(self):
        for _ in range(2):self.settle(self.tick()['preview'])
    def closing(self):
        self.active();self.now=self.expiry-1800;return self.tick()['preview']
    def test_startup_has_no_open_position(self):
        r=self.tick();self.assertEqual(r['action'],'preview_reserved');self.assertFalse(r['closed'])
    def test_preview_does_not_fill(self):
        self.tick();self.assertEqual(self.s.journal.recover()['opened'],[0,0])
    def test_restart_reservation_blocks_second_preview(self):
        self.tick();self.restart();self.assertEqual(self.tick()['action'],'awaiting_independent_evidence')
    def test_partial_opening_restart(self):
        p=self.tick()['preview'];self.settle(p,1);self.restart()
        r=self.tick();self.assertEqual(r['preview']['leg'],0);self.assertEqual(r['preview']['body']['size'],1)
    def test_active_monitor_and_exit(self):
        self.active();self.assertEqual(self.tick()['action'],'monitor')
        self.now=self.expiry-1800;r=self.tick();self.assertEqual(r['preview']['leg'],1)
        self.assertTrue(r['preview']['body']['reduce_only'])
    def test_partial_close_short_before_wing(self):
        p=self.closing();self.settle(p,1);self.restart();r=self.tick()
        self.assertEqual(r['preview']['leg'],1);self.assertEqual(r['preview']['body']['size'],1);self.assertFalse(r['closed'])
    def test_zero_fill_close_is_durable_review(self):
        p=self.closing();r,_,_=self.settle(p,0);self.assertEqual(r['reason'],'terminal_zero_fill_requires_review')
        before=self.s.journal.recover();self.restart();self.assertEqual(self.tick()['action'],'review_required')
        self.assertEqual(self.s.journal.recover(),before)
    def test_timeout_does_not_resend(self):
        p=self.closing();r=self.s.observe(p['body']['client_order_id'],None,self.snapshot(),self.now)
        self.assertEqual(r['action'],'awaiting_independent_evidence');self.restart()
        self.assertEqual(self.tick()['action'],'awaiting_independent_evidence')
    def test_rejection_is_not_proof_of_no_submission(self):
        p=self.tick()['preview'];r=self.s.observe(p['body']['client_order_id'],{'success':False},self.snapshot(),self.now)
        self.assertFalse(r['closed']);self.assertEqual(self.tick()['action'],'awaiting_independent_evidence')
    def test_delayed_fill_history(self):
        p=self.tick()['preview'];response=self.response(p);snapshot=self.evidence(p,response);missing=copy.deepcopy(snapshot);missing['fills']={}
        r=self.s.observe(p['body']['client_order_id'],response,missing,self.now)
        self.assertEqual(r['action'],'awaiting_independent_evidence');self.assertEqual(self.s.journal.recover()['opened'],[0,0])
        self.restart();r=self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)
        self.assertEqual(r['action'],'fixture_receipt_reconciled')
    def test_duplicate_terminal_receipt(self):
        p=self.tick()['preview'];_,response,snapshot=self.settle(p);before=self.s.journal.recover();self.restart()
        r=self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)
        self.assertEqual(r['action'],'duplicate_fixture_receipt');self.assertEqual(self.s.journal.recover(),before)
    def test_conflicting_duplicate(self):
        p=self.tick()['preview'];_,response,snapshot=self.settle(p);response['result']['id']+=10
        with self.assertRaises(ValueError):self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)
    def test_independent_position_mismatch_never_adopts(self):
        p=self.tick()['preview'];response=self.response(p);snapshot=self.evidence(p,response);snapshot['positions']={}
        r=self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)
        self.assertEqual(r['action'],'review_required');self.assertEqual(self.s.journal.recover()['opened'],[0,0])
        self.restart();self.assertEqual(self.tick()['action'],'review_required')
    def test_manual_close_is_review_not_closed(self):
        self.active();self.positions={};self.assertEqual(self.tick()['action'],'review_required')
    def test_unknown_external_position_latched(self):
        self.positions={'999':1};self.assertEqual(self.tick()['action'],'review_required')
        self.positions={};self.restart();self.assertEqual(self.tick()['action'],'review_required')
    def test_incomplete_snapshot_never_flat(self):
        for key in ('positions','open_count','fill_history_complete'):
            snapshot=self.snapshot();del snapshot[key]
            with self.assertRaises(ValueError):self.tick(snapshot)
    def test_bool_position_or_count_rejected(self):
        for patch_values in ({'positions':{'1':True}},{'open_count':False},{'fill_history_complete':'yes'}):
            snapshot=self.snapshot();snapshot.update(patch_values)
            with self.assertRaises(ValueError):self.tick(snapshot)
    def test_network_interruption_is_no_progress(self):
        before=self.s.journal.recover()
        with self.assertRaises(ValueError):self.s.tick(None,{}, {},self.now)
        self.assertEqual(before,self.s.journal.recover())
    def test_stale_and_future_snapshot(self):
        for ended in (self.now-31,self.now+1):
            snapshot=self.snapshot();snapshot['ended']=ended
            with self.assertRaises(ValueError):self.tick(snapshot)
    def test_stale_quotes_no_reservation(self):
        _,q=market_fixture(self.plan,self.now)
        for v in q.values():v['quote_timestamp']-=31
        self.assertEqual(self.tick(quotes=q)['action'],'waiting_for_quotes')
        self.assertEqual(self.tick()['action'],'preview_reserved')
    def test_expiry_during_downtime(self):
        self.active();self.restart();self.now=self.expiry
        with self.assertRaisesRegex(ValueError,'settlement'):self.tick()
    def test_cross_account_and_changed_identity(self):
        snapshot=self.snapshot();snapshot['account']='9994574'
        with self.assertRaises(ValueError):self.tick(snapshot)
        with self.assertRaises(ValueError):OfflineSupervisor(self.path,self.plan,'9994574',[1,2],self.expiry)
    def test_corrupt_committed_receipt(self):
        self.settle(self.tick()['preview'])
        with connection(self.path) as db:db.execute("UPDATE sim_receipts SET payload='{}' WHERE seq=1")
        with self.assertRaises(ValueError):self.tick()
    def test_unowned_simulation_fill(self):
        self.s.journal.append(fill('external','open_fill',0,1,5,.01));self.positions={'1':1}
        with self.assertRaisesRegex(ValueError,'ownership'):self.tick()
    def test_existing_simulation_not_adopted(self):
        path=Path(self.d.name)/'other.sqlite';j=Journal(path,self.plan);j.append(fill('x','open_fill',0,1))
        with self.assertRaisesRegex(ValueError,'adoption'):OfflineSupervisor(path,self.plan,'1234574',[1,2],self.expiry)
    def test_transaction_interruption_rolls_back_ownership_and_progress(self):
        p=self.tick()['preview'];response=self.response(p);snapshot=self.evidence(p,response);original=self.s.journal._insert
        def interrupted(db,event):original(db,event);raise RuntimeError('injected process interruption')
        with patch.object(self.s.journal,'_insert',side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)
        self.restart();self.assertEqual(self.s.journal.recover()['opened'],[0,0])
        self.assertEqual(self.s.observe(p['body']['client_order_id'],response,snapshot,self.now)['action'],'fixture_receipt_reconciled')
    def test_closed_order_with_residual_rejected(self):
        p=self.tick()['preview'];response=self.response(p,1);response['result']['state']='closed'
        with self.assertRaises(ValueError):self.s.observe(p['body']['client_order_id'],response,self.snapshot(),self.now)
    def test_deleted_request_fence_detected(self):
        self.tick()
        with connection(self.path) as db:db.execute('DELETE FROM offline_requests')
        with self.assertRaisesRegex(ValueError,'fence'):self.tick()
    def test_corrupted_independent_proof_detected(self):
        self.settle(self.tick()['preview'])
        with connection(self.path) as db:
            proof=json.loads(db.execute('SELECT proof FROM offline_requests').fetchone()[0]);proof[0]['commission']='.02'
            db.execute('UPDATE offline_requests SET proof=?',(json.dumps(proof),))
        with self.assertRaisesRegex(ValueError,'economics'):self.tick()
    def test_foreign_database_is_never_modified(self):
        import hashlib
        p=Path(self.d.name)/'foreign.sqlite'
        with connection(p) as db:db.execute('CREATE TABLE preserved_history(id INTEGER)')
        before=hashlib.sha256(p.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError,'foreign database'):OfflineSupervisor(p,self.plan,'1234574',[1,2],self.expiry)
        self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),before)
    def test_quote_expiry_and_pending_observation_do_not_report_closed(self):
        snapshot=self.snapshot();snapshot['open_count']=1
        self.assertEqual(self.tick(snapshot)['action'],'review_required')
    def test_no_network_or_transmission_surface(self):
        with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('network forbidden')):
            self.active();self.assertEqual(self.tick()['action'],'monitor')
        self.assertFalse(hasattr(self.s,'submit'));self.assertFalse(self.tick()['execution_enabled'])


class ClosureSchemaRegression(unittest.TestCase):
    def test_history_completeness_requires_boolean_true(self):
        with tempfile.TemporaryDirectory() as d:
            plan=Plan('BTC',EXPIRY,(Leg('C',100,1,5),));j=Journal(Path(d)/'j.sqlite',plan)
            s=dict(account='1234574',ended=100,positions={},open_count=0,fill_history_complete='yes')
            self.assertIn('fill_history_incomplete',reconcile(j,'1234574',[1],s,100,200)['reasons'])

    def test_missing_position_fields_cannot_prove_closure(self):
        body=dict(product_id=1,side='sell',size=1,limit_price='9',reduce_only=True)
        receipt=dict(terminal=True,order_id=11,reported_filled=1,average_fill_price='10')
        f=dict(id='f',order_id='11',product_id='1',symbol='C-BTC-100-071226',side='sell',size=1,price='10',commission='.01',type='normal',settling_asset='USD')
        base=dict(account='1234574',ended=100,fill_history_complete=True,fills={'f':f},positions={},open_count=0)
        for key in ('positions','open_count'):
            s=copy.deepcopy(base);del s[key]
            r=close_evidence('1234574',body,receipt,f['symbol'],s,100)
            self.assertFalse(r['closed']);self.assertTrue(r['review_required'])


class AllExistingStrategies(unittest.TestCase):
    def test_sixteen_bundles_with_partial_fills_and_restarts(self):
        with patch('urllib.request.OpenerDirector.open',side_effect=AssertionError('network forbidden')):r=run()
        self.assertEqual(r['bundles'],16);self.assertTrue(all(x['closed'] for x in r['results']))
        self.assertEqual(sum(x['partial_fill_steps'] for x in r['results']),160)
        self.assertFalse(r['execution_enabled']);self.assertFalse(r['actual_exchange_margin_verified'])

if __name__=='__main__':unittest.main()
