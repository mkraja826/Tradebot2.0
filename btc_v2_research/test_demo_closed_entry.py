import copy
import unittest
from unittest.mock import patch
import btc_v2_research.test_demo_engine as engine_fixture
from btc_v2_research.test_demo_engine import protective,NOW
from btc_v2_research.demo_recovery_journal import RecoveryJournal


class ClosedEntryTests(unittest.TestCase):
    def setUp(self):
        self.f=engine_fixture.EngineTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.entry();self.parent=next(iter(self.f.venue.orders.values()))
        self.parent['created_at']=NOW*1_000_000
        q=self.parent['size'];self.quantity=q
        self.stop=protective(102,'stop_loss_order','59000',q)
        self.target=protective(103,'take_profit_order','62000',q)
        for i,row in enumerate((self.stop,self.target)):
            row.update(side='sell',state='closed' if i==0 else 'cancelled',
                       unfilled_size=0 if i==0 else q,bracket_order=True,
                       created_at=NOW*1_000_000+100000+i)
        self.f.venue.positions=[]
        self.f.venue.orders.update({102:self.stop,103:self.target})
        self.fills=[dict(id='entry',order_id=str(self.parent['id']),product_id=84,product_symbol='BTCUSD',
                        side='buy',size=str(q),price='60000',commission='.01',settling_asset_symbol='USD',created_at=NOW*1000000),
                    dict(id='exit',order_id='102',product_id=84,product_symbol='BTCUSD',
                        side='sell',size=str(q),price='59000',commission='.01',settling_asset_symbol='USD',created_at=(NOW+30)*1000000)]
        original=self.f.venue.pages
        def pages(path,params):
            if path=='/v2/orders':return original(path,params)
            if path=='/v2/orders/history':return copy.deepcopy(list(self.f.venue.orders.values()))
            if path=='/v2/fills':return copy.deepcopy(self.fills)
            raise AssertionError('unexpected read')
        self.f.venue.pages=pages;self.f.now+=60
        self.before_calls=len(self.f.venue.calls)

    def reconcile(self):return self.f.engine.reconcile(self.f.snapshot())

    def test_closed_bracket_requires_two_fresh_flat_observations_and_survives_restart(self):
        intent=self.f.journal.state('position')['entry_intent']
        self.assertEqual(self.reconcile()['reason'],'closed_entry_flat_confirmation_pending')
        self.assertFalse(self.f.journal.state('position')['position_seen'])
        self.f.journal.close();self.f.journal=RecoveryJournal(self.f.directory.name,'11');self.f.engine.journal=self.f.journal
        self.f.now+=5;self.assertEqual(self.reconcile()['status'],'blocked')
        self.f.now+=6;self.assertEqual(self.reconcile()['reason'],'authenticated_closed_bracket')
        self.assertIsNone(self.f.journal.state('position'))
        self.assertEqual(self.f.journal.state('closed_entry:'+intent)['exit_quantity'],self.quantity)
        self.assertEqual(self.f.journal.owned_order(102)['state'],'closed')
        self.assertEqual(self.reconcile()['status'],'flat')
        self.assertEqual(len(self.f.venue.calls),self.before_calls)

    def test_missing_or_extra_fill_and_wrong_settlement_never_clear_state(self):
        baseline=copy.deepcopy(self.fills)
        cases=[baseline[:1],baseline+[dict(baseline[1],id='extra',order_id='999')],
               [baseline[0],dict(baseline[1],size='1')],
               [baseline[0],dict(baseline[1],settling_asset_symbol='OTHER')],
               [baseline[0],dict(baseline[1],user_id='foreign')],baseline+[baseline[1]]]
        for rows in cases:
            with self.subTest(rows=rows):
                self.fills=rows;self.assertEqual(self.reconcile()['status'],'blocked')
                self.assertIsNotNone(self.f.journal.state('position'))
                self.assertIsNone(self.f.journal.owned_order(102))
        self.assertEqual(len(self.f.venue.calls),self.before_calls)

    def test_invalid_children_parent_and_extra_orders_are_not_adopted(self):
        for key,value in [('reduce_only',False),('bracket_order',False),('stop_price','58000'),
                          ('side','buy'),('unfilled_size',1),('state','pending'),
                          ('created_at',(NOW+40)*1000000),('user_id','foreign')]:
            old=copy.deepcopy(self.stop)
            with self.subTest(key=key):
                self.stop[key]=value;self.assertEqual(self.reconcile()['status'],'blocked')
                self.assertIsNotNone(self.f.journal.state('position'))
            self.stop.clear();self.stop.update(old)
        self.f.venue.orders[104]=dict(self.target,id=104)
        self.assertEqual(self.reconcile()['status'],'blocked')
        self.assertIsNone(self.f.journal.owned_order(102))

    def test_network_failure_is_redacted_and_never_retried_as_order(self):
        # Capture before simulating the history failure; no live network exists here.
        self.f.venue.pages=lambda path,params:[] if path=='/v2/orders' else (_ for _ in ()).throw(TimeoutError('private response'))
        result=self.reconcile()
        self.assertEqual(result['error_type'],'TimeoutError')
        self.assertNotIn('private',str(result))
        self.assertEqual(len(self.f.venue.calls),self.before_calls)

    def test_atomic_failure_preserves_position_and_no_partial_ownership(self):
        self.reconcile();self.f.now+=11
        original=self.f.journal._store_owned
        def fail(row,origin):
            original(row,origin)
            if row['id']==103:raise OSError('simulated commit boundary failure')
        with patch.object(self.f.journal,'_store_owned',side_effect=fail):
            self.assertEqual(self.reconcile()['status'],'blocked')
        self.assertIsNotNone(self.f.journal.state('position'))
        self.assertIsNone(self.f.journal.owned_order(102))
        self.assertEqual(self.reconcile()['status'],'flat')

    def test_missing_confirmed_ack_and_future_fills_stay_blocked(self):
        with patch.object(self.f.journal,'acknowledged_entry',return_value=None):
            self.assertEqual(self.reconcile()['status'],'blocked')
        self.fills[1]['created_at']=(self.f.now+60)*1000000
        self.assertEqual(self.reconcile()['status'],'blocked')
        self.assertIsNotNone(self.f.journal.state('position'))

    def test_changed_proof_restarts_flat_confirmation(self):
        self.reconcile();self.f.now+=11
        self.fills[1]['commission']='.02'
        self.assertEqual(self.reconcile()['reason'],'closed_entry_flat_confirmation_pending')
        self.assertIsNotNone(self.f.journal.state('position'))
        self.f.now+=11;self.assertEqual(self.reconcile()['status'],'flat')
