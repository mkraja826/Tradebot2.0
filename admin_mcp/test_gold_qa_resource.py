"""Disposable QA publication and resource registration tests."""
import sqlite3
import tempfile
import unittest
import os
from pathlib import Path
from contextlib import closing
from gold_qa_coverage_export import _publish
from gold_qa_resource import RESOURCE,DESTINATION,propose,inspect_snapshot,inspect_registered

class QAResourceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.source=self.root/"source.sqlite"
        self.dest=self.root/"output.sqlite"
        self.now=2000000
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute("CREATE TABLE scans(boundary INTEGER,started REAL,finished REAL,detail TEXT)")
            db.execute("INSERT INTO scans VALUES (?,?,?,?)",(1,self.now-20,self.now-19,"private detail fixture"))
        os.utime(self.source,(self.now-10,self.now-10))
        self.cfg={"version":1,"approval_database":"/var/lib/recover-approval/passkeys.sqlite",
                  "units":["tb2-gold-qa-export.service"],"configurations":{},"databases":{"other":"/tmp/other.sqlite"},"cleanup":{}}
    def test_mapping_preserves_existing_policy(self):
        proposed=propose(self.cfg)
        self.assertEqual(proposed["databases"][RESOURCE],str(DESTINATION))
        self.assertEqual(proposed["databases"]["other"],"/tmp/other.sqlite")
        self.assertEqual(proposed["units"],self.cfg["units"])
        self.assertNotIn(RESOURCE,self.cfg["databases"])
        self.assertEqual(propose(proposed),proposed)
    def test_mapping_collision_denied(self):
        self.cfg["databases"][RESOURCE]="/tmp/wrong.sqlite"
        with self.assertRaises(PermissionError):propose(self.cfg)
    def test_unconfigured_is_not_ready(self):
        self.assertEqual(inspect_registered(self.cfg)["status"],"not_provisioned")
    def test_roundtrip_minimized_export_freshness(self):
        _publish(self.source,self.dest,self.now)
        result=inspect_snapshot(self.dest,self.now)
        self.assertEqual((result["status"],result["rows"],result["integrity"]),("fresh",1,"ok"))
        self.assertFalse(result["broker_evidence_verified"])
        self.assertNotIn(b"private detail fixture",self.dest.read_bytes())
        self.assertEqual(inspect_snapshot(self.dest,self.now+3601)["status"],"stale")
    def test_inconsistent_metadata_rejected(self):
        _publish(self.source,self.dest,self.now)
        with closing(sqlite3.connect(self.dest)) as db,db:
            db.execute("UPDATE export_metadata SET row_count=100")
        with self.assertRaises(ValueError):inspect_snapshot(self.dest,self.now)
    def test_sidecar_and_symlink_rejected(self):
        _publish(self.source,self.dest,self.now)
        side=Path(str(self.dest)+"-wal")
        side.touch()
        with self.assertRaises(PermissionError):inspect_snapshot(self.dest,self.now)
        side.unlink()
        link=self.root/"link.sqlite"
        link.symlink_to(self.dest)
        with self.assertRaises(PermissionError):inspect_snapshot(link,self.now)
    def test_host_uses_specialized_inspector(self):
        from host_operations import Host
        self.assertEqual(Host(self.cfg).inspect_database(RESOURCE)["status"],"not_provisioned")
