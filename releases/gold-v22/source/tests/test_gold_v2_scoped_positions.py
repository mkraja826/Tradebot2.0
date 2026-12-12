import unittest
from recover_trading.gold_v2_mark_entry import verified_positions,prepare_mark
from test_gold_v2_entry_adapter import ReadBroker
from test_gold_v2_mark_entry import envelope
from test_gold_v2_hybrid import ticker,NOW


class CompactBroker(ReadBroker):
    def __init__(self,compact=None,broad=None):
        self.compact={"size":0,"entry_price":"0"} if compact is None else compact
        self.broad=[] if broad is None else broad
        self.reads=[]
    def positions(self,pid):self.reads.append(('compact',pid));return self.compact
    def margined_positions(self,pid):self.reads.append(('broad',pid));return self.broad


class ScopedPositionTests(unittest.TestCase):
    def test_compact_flat_requires_agreeing_scoped_read(self):
        b=CompactBroker()
        self.assertEqual(verified_positions(b,42,'123'),[dict(product_id=42,size=0,entry_price='0')])
        self.assertEqual(b.reads,[('compact',42),('broad',42)])

    def test_explicit_foreign_scope_cannot_be_overwritten(self):
        for patch in ({'product_id':43},{'product_symbol':'BTCUSD'},{'symbol':'BTCUSD'},{'user_id':'456'}):
            with self.subTest(patch=patch),self.assertRaises(ValueError):
                verified_positions(CompactBroker(dict(size=0,**patch)),42,'123')

    def test_broad_foreign_or_ambiguous_exposure_rejected(self):
        for broad in ([dict(product_id=43,size=0)],[dict(product_id=42,size=0,user_id='456')],
                      [dict(product_id=42,size=1)],[dict(product_id=42,size=1),dict(product_id=42,size=-1)],
                      dict(product_id=42,size=0),[dict(size=0)]):
            with self.subTest(broad=broad),self.assertRaises(ValueError):
                verified_positions(CompactBroker(broad=broad),42,'123')

    def test_missing_nonfinite_and_boolean_size_rejected(self):
        for compact in ({},{'size':'NaN'},{'size':True},{'size':'Infinity'}):
            with self.subTest(compact=compact),self.assertRaises((ValueError,KeyError)):
                verified_positions(CompactBroker(compact=compact),42,'123')

    def test_list_response_retains_explicit_product_identity(self):
        with self.assertRaises(ValueError):verified_positions(CompactBroker(compact=[{'size':0}]),42,'123')
        self.assertEqual(verified_positions(ReadBroker(),42,'123'),[dict(product_id=42,size=0)])

    def test_open_exposure_still_blocks_preparation(self):
        b=CompactBroker(compact=dict(size=1,entry_price='100'),broad=[dict(product_id=42,size=1)])
        result,_=prepare_mark(b,envelope(),ticker(1,100),reference_pid=1,
                              expected_gold_account='123',allocation_fraction=.1,clock=lambda:NOW)
        self.assertEqual(result['status'],'existing_exposure')

    def test_read_failure_does_not_allow_entry(self):
        b=CompactBroker();b.margined_positions=lambda pid:(_ for _ in ()).throw(TimeoutError())
        with self.assertRaises(TimeoutError):verified_positions(b,42,'123')
