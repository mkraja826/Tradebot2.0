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


class JournalReaderTests(unittest.TestCase):
    def setUp(self):
        import tempfile,sqlite3
        from pathlib import Path
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=self.root/'episodes.sqlite'
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE sample(value INTEGER)');db.execute('INSERT INTO sample VALUES (1)')
    def test_brief_exclusive_writer_longer_than_two_seconds_is_observed_readonly(self):
        import sqlite3,threading
        from gold_readonly_probe import _open_journal
        ready=threading.Event();release=threading.Event();errors=[]
        def writer():
            try:
                with sqlite3.connect(self.path) as db:
                    db.execute('BEGIN EXCLUSIVE');ready.set();release.wait(2.25)
            except BaseException as exc:errors.append(exc);ready.set()
        thread=threading.Thread(target=writer);thread.start()
        try:
            self.assertTrue(ready.wait(2))
            db=_open_journal(self.root,'episodes.sqlite')
            try:
                self.assertEqual(db.execute('SELECT value FROM sample').fetchall(),[(1,)])
                with self.assertRaises(sqlite3.OperationalError):db.execute('INSERT INTO sample VALUES (2)')
            finally:db.close()
        finally:release.set();thread.join(3)
        self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
    def test_long_busy_writer_still_fails_closed_without_writing(self):
        import sqlite3
        from unittest.mock import patch
        import gold_readonly_probe as probe
        writer=sqlite3.connect(self.path);writer.execute('BEGIN EXCLUSIVE')
        try:
            with patch.object(probe,'JOURNAL_READ_TIMEOUT_SECONDS',.05):
                db=probe._open_journal(self.root,'episodes.sqlite')
                try:
                    with self.assertRaisesRegex(sqlite3.OperationalError,'locked'):db.execute('SELECT * FROM sample').fetchall()
                finally:db.close()
        finally:writer.rollback();writer.close()
    def test_reader_rejects_unexpected_paths_and_symlinks(self):
        from gold_readonly_probe import _open_journal
        for name in ('../episodes.sqlite','other.sqlite'):
            with self.assertRaises(ValueError):_open_journal(self.root,name)
        (self.root/'orders.sqlite').symlink_to(self.path)
        with self.assertRaises(ValueError):_open_journal(self.root,'orders.sqlite')
