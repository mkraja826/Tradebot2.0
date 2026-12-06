"""Bounded aggregate diagnostics history for unified public research.
No account access, broker adapter or trading actions.
"""
import argparse, json, os, pathlib, tempfile, time, unittest
import research

MAX_REPORTS=4320
MAX_BYTES=65536
MIN_FREE=2*1024**3

def save(folder,report,now=None):
    folder=pathlib.Path(folder);now=int(time.time()) if now is None else now
    if report.get("mode")!="unified_public_research" or report.get("execution_enabled") is not False:
        raise ValueError("unexpected report mode")
    stamp=report.get("completed_at")
    if type(stamp) is not int or not 1500000000<=stamp<=now+30:
        raise ValueError("invalid report timestamp")
    data=json.dumps(report,allow_nan=False,sort_keys=True,separators=(",",":")).encode()
    if len(data)>MAX_BYTES:raise ValueError("oversize report")
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    fs=os.statvfs(folder)
    if fs.f_bavail*fs.f_frsize<MIN_FREE+len(data)*2:raise OSError("low disk")
    target=folder/f"{stamp}.json"
    if target.exists() and target.read_bytes()!=data:raise ValueError("conflicting report")
    def write(path):
        with tempfile.NamedTemporaryFile(dir=folder,prefix=".report-",delete=False) as f:
            try:
                f.write(data);f.flush();os.fsync(f.fileno());os.replace(f.name,path)
            finally:
                if os.path.exists(f.name):os.unlink(f.name)
    if not target.exists():write(target)
    write(folder/"latest.json")
    reports=sorted(p for p in folder.glob("*.json") if p.stem.isdigit())
    for p in reports[:-MAX_REPORTS]:p.unlink()
    return len(reports[-MAX_REPORTS:])

class Tests(unittest.TestCase):
    def record(self):return dict(mode="unified_public_research",execution_enabled=False,completed_at=1700000000)
    def test_save(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch("os.statvfs") as v:
            v.return_value.f_bavail=10**7;v.return_value.f_frsize=4096
            self.assertEqual(save(d,self.record(),1700000000),1)
            self.assertEqual(save(d,self.record(),1700000000),1)
            self.assertEqual(json.loads((pathlib.Path(d)/"latest.json").read_text()),self.record())
    def test_conflict(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch("os.statvfs") as v:
            v.return_value.f_bavail=10**7;v.return_value.f_frsize=4096
            save(d,self.record(),1700000000)
            with self.assertRaises(ValueError):save(d,dict(self.record(),other=1),1700000000)
    def test_mode(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):save(d,dict(self.record(),execution_enabled=True),1700000000)
    def test_future(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):save(d,self.record(),1600000000)
    def test_retention(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as d,patch("os.statvfs") as v,patch(__name__+".MAX_REPORTS",2):
            v.return_value.f_bavail=10**7;v.return_value.f_frsize=4096
            for i in range(3):save(d,dict(self.record(),completed_at=1700000000+i),1700000003)
            self.assertEqual(len(list(pathlib.Path(d).glob("170*.json"))),2)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true")
    p.add_argument("--state-dir");p.add_argument("--paths",type=int,default=1000)
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.state_dir:p.error("dedicated state directory required")
    r=research.run(a.paths)
    n=save(a.state_dir,r)
    print(json.dumps(dict(reports=n,**r),allow_nan=False))
