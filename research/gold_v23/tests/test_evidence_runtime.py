from pathlib import Path
import test_operational_runtime as rt
from research.gold_v23.decision_evidence import Observer,Store
from unittest.mock import patch
import unittest, tempfile
class Integration(unittest.TestCase):
    for name in ("setUp","make","archive","collector_flat","gate_patch"):
        locals()[name]=getattr(rt.RuntimeTests,name)
    def check(self,failure):
        with tempfile.TemporaryDirectory() as td, self.gate_patch():
            x=self.make(True)
            x._leased=True
            original=self.b._request
            mutations=[]
            def request(method,path,**kw):
                if method=="GET":return original(method,path,**kw)
                mutations.append(method)
                raise TimeoutError("fixture only")
            self.b._request=request
            store=Store(Path(td)/"isolated"/"ev.sqlite",reserve=10**12 if failure else 0)
            watcher=Observer(store,scope=self.scope,journal=self.j,unit=self.config.contract_units)
            x.evidence=watcher
            with patch("research.gold_v23.continuity_evidence.sample_sources",return_value={}):
                watcher.start()
                try:
                    out=x.cycle()
                    watcher.queue.join()
                finally:
                    watcher.stop.set()
                    watcher.worker.join(3)
            self.assertEqual(out["status"],"unknown")
            self.assertEqual(mutations,["POST"])
            self.assertEqual(self.j.report()["commands"],[("entry","unknown",1)])
            if failure:
                self.assertEqual(watcher.error,"low_space")
                self.assertEqual(watcher.failed,1)
                return
            self.assertIsNone(watcher.error)
            r=store.recent(1)[0]
            self.assertEqual(r["management"]["outcome"],"unknown")
            self.assertTrue(r["management"]["submitted"])
            self.assertTrue(r["ranking"])
            self.assertTrue(r["cost"]["reference"])
            self.assertEqual(r["continuity"]["status"],"observed")
            self.assertEqual(r["anomaly"]["status"],"observed")
            self.assertEqual(r["command_states"][0]["state"],"unknown")
    def test_worker(self):self.check(False)
    def test_pressure(self):self.check(True)
    def test_private_location(self):
        from research.gold_v23.decision_evidence import PATH
        from research.gold_v23.operational_entry import DATA_ROOT,STATUS_PATH
        self.assertNotIn(DATA_ROOT,PATH.parents)
        self.assertEqual(PATH.parent.parent,STATUS_PATH.parent)

if __name__=="__main__":unittest.main()
