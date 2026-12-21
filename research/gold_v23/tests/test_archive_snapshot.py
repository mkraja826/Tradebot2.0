import gzip,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.decision_evidence import Store
from research.gold_v23.evidence_retention import archive


class Snapshot(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p=Path(t.name)
        self.s=Store(self.p/'data'/'s',days=1,reserve=0)
        self.dst=self.p/'copy.gz'
        for i in range(180):self.s.append(dict(at=i+1,n=i))

    def test_expiry_during_compression(self):
        original=gzip.GzipFile.write
        called=[]
        def rotate(stream,data):
            if not called:
                called.append(True)
                self.s.append(dict(at=100000))
            return original(stream,data)
        with patch.object(gzip.GzipFile,"write",rotate):
            m=archive(self.s,self.dst,0,5000)
        self.assertEqual(m['rows'],180)
        with gzip.open(self.dst) as f:self.assertEqual([json.loads(l)["n"] for l in f],list(range(180)))
        self.assertEqual(archive(self.s,self.dst,0,5000),m)
        self.assertEqual(len(self.s.recent(200)),1)

    def test_retry_after_interruption(self):
        with patch.object(gzip.GzipFile,"write",side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):archive(self.s,self.dst,0,5000)
        self.assertFalse(self.dst.exists())
        self.assertEqual(len(self.s.recent(200)),180)
        self.s.append(dict(at=100000))
        self.assertEqual(archive(self.s,self.dst,0,5000)['rows'],180)
        self.dst.write_bytes(b"damaged")
        with self.assertRaises((OSError,ValueError)):archive(self.s,self.dst,0,5000)

    def test_selection(self):
        self.assertEqual(archive(self.s,self.dst,5,8)["rows"],3)
        self.assertEqual(len(self.s.recent(200)),180)
