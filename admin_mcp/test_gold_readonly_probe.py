"""Read-only evidence identity: quotes may move; exposure must not change."""
import copy
import hashlib
import json
import unittest
from gold_readonly_probe import position_identity

class PositionIdentityTests(unittest.TestCase):
    def setUp(self):
        self.position=dict(product_id=123,user_id=456,size=-7,entry_price='4100.12',
            margin='20',liquidation_price='5000',mark_price='4101.1',side='sell')
    def test_market_tick_preserves_identity_and_approval_digest(self):
        before=copy.deepcopy(self.position);after=dict(before,mark_price='4101.2')
        a=position_identity([before]);b=position_identity([after])
        self.assertEqual(a,b)
        self.assertEqual(hashlib.sha256(json.dumps(a,sort_keys=True).encode()).digest(),
                         hashlib.sha256(json.dumps(b,sort_keys=True).encode()).digest())
        self.assertEqual(before,self.position) # Original reconciliation evidence retained.
        self.assertEqual(after['mark_price'],'4101.2')
    def test_every_exposure_and_risk_field_remains_bound(self):
        for field in ('product_id','user_id','size','entry_price','margin','liquidation_price','side'):
            with self.subTest(field=field):
                changed=dict(self.position);changed[field]='different'
                self.assertNotEqual(position_identity([self.position]),position_identity([changed]))
    def test_unknown_fields_are_not_ignored(self):
        self.assertNotEqual(position_identity([self.position]),position_identity([dict(self.position,new_exchange_field=1)]))
    def test_flat_is_distinct_from_owned_exposure(self):
        self.assertEqual(position_identity([]),[])
        self.assertNotEqual(position_identity([]),position_identity([self.position]))
    def test_invalid_mark_fails_closed(self):
        for value in (None,True,False,'NaN','Infinity','-1','0',{},[],float('nan')):
            with self.subTest(value=value),self.assertRaises(ValueError):
                position_identity([dict(self.position,mark_price=value)])
    def test_malformed_rows_fail_closed(self):
        for value in ({},None,[None],['position']):
            with self.subTest(value=value),self.assertRaises(ValueError):position_identity(value)
