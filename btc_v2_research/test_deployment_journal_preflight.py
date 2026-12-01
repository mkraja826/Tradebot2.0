from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from btc_v2_research.demo_recovery_journal import RecoveryJournal
from btc_v2_research.deploy.journal_preflight import inspect


class DeploymentJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.journal = RecoveryJournal(self.temp.name, 'fixture-btc')
        self.addCleanup(self.journal.close)
        self.path = Path(self.temp.name)/'btc_v3_demo_orders.sqlite3'

    def inspect(self, **changes):
        args = dict(expected_account='fixture-btc', broker_positions=[], broker_orders=[])
        args.update(changes)
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            result = inspect(db, **args)
            self.assertFalse(db.in_transaction)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM recovery_state")
            return result

    def test_real_cleared_journal_marker_is_flat_without_inventing_checkpoint(self):
        self.journal.save_state('position', None)
        self.assertIsNone(self.journal.state('position'))
        before = self.path.read_bytes()
        result = self.inspect()
        self.assertEqual(result['position_representation'], 'cleared_json_null')
        self.assertFalse(result['position_checkpoint_present'])
        self.assertTrue(result['flat_readonly_restart_consistent'])
        self.assertFalse(result['activation_authorized'])
        self.assertEqual(self.path.read_bytes(), before)

    def test_absent_and_explicit_empty_checkpoint_remain_distinct(self):
        self.assertEqual(self.inspect()['position_representation'], 'row_absent')
        self.journal.save_state('position', dict(position=[], initial_risk=None))
        result = self.inspect()
        self.assertEqual(result['position_representation'], 'position_checkpoint')
        self.assertTrue(result['position_checkpoint_present'])
        self.assertTrue(result['flat_readonly_restart_consistent'])

    def test_nonflat_broker_or_surviving_orders_cannot_pass_flat_restart_check(self):
        self.journal.save_state('position', None)
        position = dict(product_id=84, size=3, entry_price='60000')
        self.assertFalse(self.inspect(broker_positions=[position])['flat_readonly_restart_consistent'])
        self.assertFalse(self.inspect(broker_orders=[dict(product_id=84)])['flat_readonly_restart_consistent'])
        self.journal.save_state('position', dict(position=[position], initial_risk=None))
        result = self.inspect(broker_positions=[position])
        self.assertTrue(result['checkpoint_matches_supplied_positions'])
        self.assertFalse(result['flat_readonly_restart_consistent'])

    def test_pending_or_unknown_intents_block(self):
        identity, _ = self.journal.reserve('fixture-event', dict(symbol='BTCUSD'))
        self.assertFalse(self.inspect()['flat_readonly_restart_consistent'])
        self.assertTrue(self.journal.claim(identity))
        self.assertEqual(self.inspect()['pending_intents'], 1)
        self.journal.resolve(identity, 'rejected')
        self.assertTrue(self.inspect()['flat_readonly_restart_consistent'])
        with self.journal.db:
            self.journal.db.execute("UPDATE intents SET state='unknown'")
        with self.assertRaises(ValueError): self.inspect()

    def test_wrong_account_and_foreign_product_rejected(self):
        with self.assertRaises(ValueError): self.inspect(expected_account='fixture-other')
        for key in ('broker_positions', 'broker_orders'):
            with self.assertRaises(ValueError): self.inspect(**{key:[dict(product_id=1)]})

    def test_malformed_and_ambiguous_checkpoint_rejected(self):
        for raw in ('[]', '"bad"', '{"position":null}', '{"other":[]}',
                    '{"position":[],"position":[]}', '{"position":[],"risk":NaN}'):
            with self.subTest(raw=raw):
                with self.journal.db:
                    self.journal.db.execute("INSERT OR REPLACE INTO recovery_state VALUES ('position',?)", (raw,))
                with self.assertRaises(ValueError): self.inspect()

    def test_query_only_is_required_and_callers_transaction_is_preserved(self):
        with self.assertRaises(PermissionError):
            inspect(self.journal.db, expected_account='fixture-btc', broker_positions=[], broker_orders=[])
        self.journal.db.execute('PRAGMA query_only=ON')
        self.journal.db.execute('BEGIN')
        result=inspect(self.journal.db, expected_account='fixture-btc', broker_positions=[], broker_orders=[])
        self.assertTrue(self.journal.db.in_transaction)
        self.assertFalse(result['activation_authorized'])
        self.journal.db.rollback()

    def test_failed_checkpoint_read_releases_its_own_snapshot(self):
        self.journal.save_state('position', 'malformed-shape')
        with closing(sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            with self.assertRaises(ValueError):
                inspect(db, expected_account='fixture-btc', broker_positions=[], broker_orders=[])
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute('SELECT count(*) FROM binding').fetchone()[0], 1)

    def test_corrupt_database_fails_without_recreating_schema(self):
        self.journal.close()
        self.path.write_bytes(b'corrupt database fixture')
        before = self.path.read_bytes()
        with self.assertRaises(sqlite3.DatabaseError): self.inspect()
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == '__main__': unittest.main()
