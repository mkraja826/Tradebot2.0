import sqlite3,tempfile,pathlib,unittest
from gold_checkpoint_fixture import rehearse,JOURNALS,sha
class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(prefix="gold-checkpoint-fixture-",dir="/tmp")
        self.root=pathlib.Path(self.t.name);self.src=self.root/"source";self.src.mkdir()
        for i,name in enumerate(JOURNALS):
            c=sqlite3.connect(self.src/name)
            c.execute("CREATE TABLE events(id INTEGER PRIMARY KEY, payload TEXT)")
            c.execute("INSERT INTO events VALUES (?,?)",(i,"fixture"));c.commit();c.close()
    def tearDown(self):self.t.cleanup()
    def test_complete_checkpoint(self):
        before={n:sha(self.src/n) for n in JOURNALS}
        d,r=rehearse(self.root)
        self.assertEqual(len(r["files"]),3);self.assertTrue(r["source_unchanged"])
        self.assertFalse(r["cross_database_atomicity_proven"]);self.assertFalse(r["restoration_authorized"])
        for item in r["files"]:
            p=d/item["file"];self.assertEqual(sha(p),item["sha256"])
            c=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)
            self.assertEqual(c.execute("SELECT count(*) FROM events").fetchone()[0],1);c.close()
        self.assertEqual(before,{n:sha(self.src/n) for n in JOURNALS})
    def test_missing_file(self):
        (self.src/JOURNALS[0]).unlink()
        with self.assertRaises(ValueError):rehearse(self.root)
    def test_symlink(self):
        p=self.src/JOURNALS[0];p.unlink();p.symlink_to(self.src/JOURNALS[1])
        with self.assertRaises(ValueError):rehearse(self.root)
    def test_corrupt_file(self):
        (self.src/JOURNALS[0]).write_bytes(b"invalid")
        with self.assertRaises(sqlite3.DatabaseError):rehearse(self.root)
    def test_nonfixture_refused(self):
        with self.assertRaises(ValueError):rehearse(self.root.parent)
