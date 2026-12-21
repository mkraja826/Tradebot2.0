import unittest,tempfile,os,gzip,json
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.decision_evidence import Store
from research.gold_v23.evidence_retention import archive,inspect,configured

class Bounds(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.store=Store(self.root/"private"/"obs.sqlite",mib=1,reserve=0)
    def test_archive(self):
        self.store.append(dict(at=4,status="x"))
        target=self.root/"archive.gz"
        self.assertEqual(archive(self.store,target,0,10)["rows"],1)
        with gzip.open(target) as stream:self.assertEqual(json.load(stream),self.store.recent()[0])
        self.assertEqual(archive(self.store,target,0,10)["rows"],1)
        with self.assertRaises(FileExistsError):archive(self.store,target,0,11)
        with self.assertRaises(ValueError):archive(self.store,self.store.path,0,10)
    def test_cap(self):
        for i in range(58):
            self.store.append(dict(at=i,status="x",noise=os.urandom(18000).hex()))
        self.assertLessEqual(inspect(self.store)["allocated_bytes"],1048576)
        self.assertEqual(self.store.recent(1)[0]["at"],57)
    def test_pressure(self):
        with patch("shutil.disk_usage") as disk:
            disk.return_value.free=0
            self.store.reserve=1
            with self.assertRaises(OSError):self.store.append(dict(at=42,status="x"))
            self.assertFalse(self.store.path.exists())
    def test_limits(self):
        with self.assertRaises(ValueError):configured({"GOLD_EVIDENCE_DAYS":"0"})
        self.assertEqual(configured({}).days,7)
