import copy
import json
import tempfile
import unittest
from datetime import datetime,timezone
from btc_v2_research.demo_broker_journal import BrokerJournal,fill_record
from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.test_demo_engine import NOW,EVIDENCE,WALLET


class ReadVenue:
    def __init__(self):
        self.calls=[];self.fail=False
        self.order=dict(id=10,product_id=84,product_symbol='BTCUSD',side='buy',size=33,
            unfilled_size=0,state='closed',reduce_only=True,stop_order_type='stop_loss_order',
            stop_price='59963.3',average_fill_price='59891.5',created_at=(NOW-172800)*1000000)
        self.fill=dict(id='test-fill',order_id='10',product_id=84,product_symbol='BTCUSD',
            side='buy',size='33',price='59891.5',commission='1.04947877',settling_asset_symbol='USD',
            created_at=datetime.fromtimestamp(NOW-20,timezone.utc).isoformat())

    def get(self,path):
        self.calls.append(('get',path))
        if path=='/v2/wallet/balances':return copy.deepcopy(WALLET['result'])
        if path=='/v2/orders/10':return copy.deepcopy(self.order)
        raise AssertionError('unapproved test read')

    def pages(self,path,params):
        self.calls.append(('pages',path,dict(params)))
        assert params['product_ids']=='84'
        if self.fail:raise TimeoutError('upstream response must not be persisted')
        if path=='/v2/fills':return [copy.deepcopy(self.fill)]
        if path=='/v2/orders/history':return []  # Long-lived stop created before the current query window.
        raise AssertionError('unapproved test history')


class BrokerJournalTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.journal=RecoveryJournal(self.directory.name,'11');self.addCleanup(lambda:self.journal.close())
        self.now=NOW;self.venue=ReadVenue()
        self.provider=BrokerJournal(self.journal,self.venue,EVIDENCE,clock=lambda:self.now)

    def test_authenticated_close_fill_persists_and_is_idempotent_across_restart(self):
        self.assertTrue(self.provider.sync()['current'])
        self.assertIn(('get','/v2/orders/10'),self.venue.calls)
        self.assertEqual(self.journal.db.execute('SELECT count(*) FROM broker_fills').fetchone()[0],1)
        self.journal.close();self.journal=RecoveryJournal(self.directory.name,'11');self.provider.journal=self.journal
        self.now+=60;self.assertTrue(self.provider.sync()['current'])
        self.assertEqual(self.journal.db.execute('SELECT count(*) FROM broker_fills').fetchone()[0],1)
        report=self.journal.broker_report();row=report['fills'][0]
        self.assertEqual(row['price'],'59891.5');self.assertEqual(row['quantity'],33)
        self.assertNotIn('id',row);self.assertNotIn('order_id',row);self.assertFalse(report['funding_collected'])
        self.assertEqual(self.journal.db.execute('SELECT count(*) FROM broker_order_history').fetchone()[0],1)

    def test_incomplete_or_failed_read_never_advances_watermark(self):
        self.venue.fail=True
        with self.assertRaises(TimeoutError):self.provider.sync()
        self.assertIsNone(self.journal.state('broker_history'));self.assertFalse(self.provider.ready())
        self.assertEqual(self.journal.db.execute('SELECT count(*) FROM broker_fills').fetchone()[0],0)

    def test_changed_fill_conflicts_and_rolls_back_checkpoint(self):
        self.provider.sync();before=self.journal.state('broker_history')
        self.venue.fill['price']='59892';self.now+=60
        with self.assertRaisesRegex(ValueError,'conflicting_broker_fill'):self.provider.sync()
        self.assertEqual(self.journal.state('broker_history'),before)
        self.assertEqual(self.journal.broker_report()['fills'][0]['price'],'59891.5')

    def test_foreign_product_account_and_settlement_are_rejected(self):
        for key,value in [('product_id',85),('user_id','22'),('settling_asset_symbol','USDT')]:
            row=dict(self.venue.fill,**{key:value})
            with self.subTest(key=key),self.assertRaises(ValueError):fill_record(row,'11')
        with self.assertRaises(ValueError):BrokerJournal(self.journal,self.venue,dict(EVIDENCE,btc_id='22'))

    def test_wrong_credential_identity_prevents_history_reads(self):
        real=self.venue.get
        self.venue.get=lambda path:[dict(user_id='22')] if path=='/v2/wallet/balances' else real(path)
        with self.assertRaises(ValueError):self.provider.sync()
        self.assertFalse(any(call[0]=='pages' for call in self.venue.calls))

    def test_outage_catchup_remains_ineligible_until_current(self):
        old=NOW*1000000-3*86400000000
        self.journal.save_state('broker_history',dict(through_us=old,complete=True,collection_started_us=old))
        # No fills in this older catch-up window; actual subsequent windows will
        # eventually observe the existing current fill without resubmitting it.
        self.venue.pages=lambda path,params:[]
        self.assertFalse(self.provider.sync()['current']);self.assertFalse(self.provider.ready())
        self.assertLess(self.journal.state('broker_history')['through_us'],NOW*1000000)

    def test_stale_watermark_blocks_actual_execution_before_sender(self):
        from btc_v2_research import test_demo_engine as fixture
        case=fixture.EngineTests();case.setUp()
        try:
            case.engine.broker_history=self.provider
            result=case.entry()
            self.assertEqual(result['reason'],'broker_history_not_current');self.assertFalse(case.venue.calls)
        finally:case.doCleanups()
