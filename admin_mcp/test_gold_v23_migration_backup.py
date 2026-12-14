"""Extend the existing maintenance checkpoint; isolated SQLite fixtures only."""
import unittest,sqlite3,json,os
from contextlib import closing
from unittest.mock import patch
import test_gold_maintenance_checkpoint as existing
import gold_maintenance_checkpoint as checkpoint

class MigrationTests(unittest.TestCase):
    setUp=existing.Tests.setUp
    guard=existing.Tests.guard
    def setup_extras(self):
        with closing(sqlite3.connect(self.src/'strategy-policy.sqlite')) as db,db:
            db.execute('CREATE TABLE settings(family,mode)');db.execute("INSERT INTO settings VALUES('mark_trend_pullback','enabled')")
        paths={'strategy_policy':('strategy-policy.sqlite',True)}
        for label,body in [('reporting_session',b'original-December-1-epoch'),('gold_configuration',b'fixture-private-configuration'),('gold_selector',b'fixture-old-selector')]:
            p=self.root/label;p.write_bytes(body);p.chmod(0o600);paths[label]=(p,False)
        return paths
    def run_backup(self,**kw):
        args=dict(request_id=existing.R,commit_sha=existing.C,manifest_sha256=existing.M,maintenance=self.guard,
            account='123',owner=os.geteuid(),source=self.src,destination=self.dest,seconds=10,trust_destination=lambda _:None)
        return checkpoint.checkpoint_v23_predecessor(**(args|kw))
    def test_same_boundary_preserves_history_settings_epoch_and_private_modes(self):
        paths=self.setup_extras();old={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch.object(checkpoint,'V23_PREDECESSOR_EXTRA',paths):r=self.run_backup()
        self.assertEqual(r['ancillary_files'],4);self.assertFalse(r['restoration_authorized'])
        for name,raw in old.items():self.assertEqual(__import__('pathlib').Path(name).read_bytes(),raw)
        root=self.dest/existing.R;doc=json.loads((root/'v23-migration-backup.json').read_bytes())
        self.assertFalse(doc['logical_cross_database_consistency_verified'])
        self.assertEqual((root/'ancillary'/'reporting_session').read_bytes(),b'original-December-1-epoch')
        for p in (root/'ancillary').iterdir():self.assertEqual(p.stat().st_mode&0o777,0o600)
    def test_absent_or_invalid_boundary_publishes_no_backup(self):
        paths=self.setup_extras();self.ok=False
        with patch.object(checkpoint,'V23_PREDECESSOR_EXTRA',paths):
            with self.assertRaises(PermissionError):self.run_backup()
        self.assertFalse((self.dest/existing.R).exists())
    def test_configuration_race_never_publishes_completed_migration_manifest(self):
        paths=self.setup_extras();original=checkpoint.digest_file
        def mutate(p,deadline):
            h=original(p,deadline)
            if p.name=='gold_selector':paths['gold_selector'][0].write_bytes(b'changed-selector')
            return h
        with patch.object(checkpoint,'V23_PREDECESSOR_EXTRA',paths),patch.object(checkpoint,'digest_file',side_effect=mutate):
            with self.assertRaises(PermissionError):self.run_backup()
        self.assertFalse((self.dest/existing.R/'v23-migration-backup.json').exists())
        self.assertTrue((self.dest/existing.R/'manifest.json').exists()) # Retain verified core on uncertainty.
