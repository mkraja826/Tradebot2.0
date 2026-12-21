import os,tempfile,unittest,threading,gzip
from pathlib import Path
from unittest.mock import patch
from research.gold_v23.decision_evidence import Store,Observer
from research.gold_v23.evidence_retention import inspect,archive


class Coverage(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p=Path(t.name)
        self.s=Store(self.p/'private'/'db',mib=1,reserve=0)

    def test_shutdown(self):
        o=Observer(self.s)
        o.start()
        o.offer(dict(observed_at=5,status="test"),{})
        a=o.shutdown()
        self.assertEqual((a["undrained"],a["written"]),(0,1))
        gate=threading.Event()
        o=Observer(self.s)
        o.process=lambda item:gate.wait(2)
        o.start()
        o.offer({}, {})
        try:self.assertEqual(o.shutdown(.01)["undrained"],1)
        finally:gate.set()
        self.assertEqual(o.shutdown()["undrained"],0)

    def test_durable(self):
        for i in range(3):
            for n in [1,2]:
                self.s.append(dict(at=i*864000+n,writer=dict(session=str(i),failed=1,dropped=n)))
        a=inspect(Store(self.s.path,mib=1))
        self.assertEqual([a[k] for k in ("saved","expired","retained","starts","drops","errors")],[6,4,2,3,6,3])

    def test_eviction_during_export(self):
        def write(i):self.s.append(dict(at=i,noise=os.urandom(18000).hex()))
        for i in range(20):write(i)
        original=gzip.GzipFile.write
        triggered=[]
        def pressure(f,b):
            if not triggered:
                triggered.append(True)
                for i in range(20,90):write(i)
            return original(f,b)
        with patch.object(gzip.GzipFile,'write',pressure):
            self.assertEqual(archive(self.s,self.p/"archive",0,20)["rows"],20)
        a=inspect(self.s)
        self.assertEqual(a["latest"],89)
        self.assertGreater(a["retained"],30)
        self.assertEqual(a["evicted"]+a["retained"],90)
        self.assertLessEqual(a["allocated_bytes"],1048576)
