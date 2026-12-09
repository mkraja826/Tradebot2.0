"""Coverage export tests using only synthetic, disposable SQLite data."""
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from contextlib import closing
import gold_qa_coverage_export as export


class CoverageExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"source.sqlite"
        self.dest=self.root/"coverage.sqlite"
        self.now=time.time()
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("CREATE TABLE scans(boundary INTEGER,started REAL,finished REAL,detail TEXT)")
            db.execute("INSERT INTO scans VALUES (?,?,?,?)",(10,self.now-120,self.now-119,"fixture-private-detail"))
        os.utime(self.source,(self.now,self.now))

    def test_minimized_export_compatible_with_sqlite_backup(self):
        before=self.source.read_bytes()
        report=export._publish(self.source,self.dest,self.now)
        self.assertEqual(report["rows"],1)
        self.assertFalse(report["scan_detail_included"])
        self.assertFalse(report["broker_evidence_verified"])
        self.assertEqual(self.source.read_bytes(),before)
        self.assertNotIn(b"fixture-private-detail",self.dest.read_bytes())
        self.assertEqual(self.dest.stat().st_mode&0o777,0o600)
        backup=self.root/"backup.sqlite"
        with closing(sqlite3.connect(self.dest.as_uri()+"?mode=ro",uri=True)) as src,closing(sqlite3.connect(backup)) as dst:
            src.backup(dst)
            self.assertEqual(dst.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(dst.execute("SELECT boundary FROM scan_coverage").fetchall(),[(10,)])
            self.assertEqual(dst.execute("SELECT row_count FROM export_metadata").fetchall(),[(1,)])

    def test_existing_host_backup_handler_accepts_minimized_artifact(self):
        from unittest.mock import patch
        import host_operations as host
        export._publish(self.source,self.dest,self.now)
        (self.root/"artifacts").mkdir()
        controller=host.Host({"databases":{"gold-qa-coverage":str(self.dest)}},self.root)
        with patch.object(host,"trusted",side_effect=Path):
            report=controller.effect("host_database_backup",{"resource":"gold-qa-coverage"})
        self.assertEqual(report["status"],"succeeded")
        self.assertTrue(report["postcondition_verified"])
        with closing(sqlite3.connect(self.root/"artifacts"/report["artifact"])) as db:
            self.assertEqual(db.execute("SELECT row_count FROM export_metadata").fetchone(),(1,))
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall(),
                             [("export_metadata",),("scan_coverage",)])

    def test_stale_export_preserves_previous_artifact(self):
        export._publish(self.source,self.dest,self.now)
        before=self.dest.read_bytes()
        os.utime(self.source,(self.now-7200,self.now-7200))
        with self.assertRaises(ValueError):
            export._publish(self.source,self.dest,self.now)
        self.assertEqual(self.dest.read_bytes(),before)

    def test_unexpected_schema_rejected(self):
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("CREATE TABLE unwanted(data TEXT)")
        os.utime(self.source,(self.now,self.now))
        with self.assertRaises(ValueError):
            export._publish(self.source,self.dest,self.now)
        self.assertFalse(self.dest.exists())

    def test_symlink_source_rejected(self):
        link=self.root/"link.sqlite"
        link.symlink_to(self.source)
        with self.assertRaises(PermissionError):
            export._publish(link,self.dest,self.now)

    def test_invalid_scan_timing_rejected(self):
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("UPDATE scans SET finished=started-1")
        os.utime(self.source,(self.now,self.now))
        with self.assertRaises(ValueError):
            export._publish(self.source,self.dest,self.now)

    def test_destination_symlink_rejected(self):
        self.dest.symlink_to(self.source)
        before=self.source.read_bytes()
        with self.assertRaises(PermissionError):
            export._publish(self.source,self.dest,self.now)
        self.assertEqual(self.source.read_bytes(),before)


if __name__=="__main__":
    unittest.main()
