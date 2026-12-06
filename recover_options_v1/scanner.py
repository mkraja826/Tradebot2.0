"""Public-data-only periodic options research collection.

No exchange account access, broker adapter, order submission, or strategy
selection. Production market quotes are archived separately from demo diagnostics.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import urllib.request
import market_data as md

PROD="https://api.india.delta.exchange/v2/tickers?contract_types=call_options,put_options"
MIN_FREE=2*1024**3

def public_rows(url):
    if url not in (PROD,md.URL):raise ValueError("unsupported source")
    req=urllib.request.Request(url,headers={"Accept":"application/json","User-Agent":"RecoverOptionsV1/1.0"})
    with urllib.request.urlopen(req,timeout=15) as r:raw=r.read(md.MAX_BYTES+1)
    if len(raw)>md.MAX_BYTES:raise ValueError("response too large")
    d=json.loads(raw)
    if d.get("success") is not True or not isinstance(d.get("result"),list):raise ValueError("invalid response")
    return md.normalize(d["result"],int(time.time()))

def archive_due(path,now):
    if not path.exists():return True
    with sqlite3.connect(path,timeout=5) as db:
        tables=db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='option_snapshots'").fetchone()
        if not tables:return True
        last=db.execute("SELECT MAX(received_at) FROM option_snapshots").fetchone()[0]
    return last is None or last//3600<now//3600

def save_status(path,data):
    fd,tmp=tempfile.mkstemp(prefix=".status-",dir=path.parent)
    try:
        with os.fdopen(fd,"w") as f:json.dump(data,f,allow_nan=False,sort_keys=True)
        os.chmod(tmp,0o640)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def scan(folder):
    folder=Path(folder)
    result=dict(mode="public_market_research",execution_enabled=False,account_verified=False,
                quote_units_verified=False,exchange_freshness_verified=False,started_at=int(time.time()))
    for name,url in (("production_public",PROD),("demo_public",md.URL)):
        try:
            rows=public_rows(url)
            result[name]=md.summarize(rows)
            if name=="production_public":
                path=folder/"production_quotes.sqlite"
                fs=os.statvfs(folder)
                if fs.f_bavail*fs.f_frsize<MIN_FREE:
                    result["archive"]="skipped_low_disk"
                elif archive_due(path,rows[0]["received_at"]):
                    md.store(path,rows)
                    result["archive"]="hourly_snapshot_saved"
                else:result["archive"]="hourly_snapshot_already_saved"
        except Exception as e:result[name+"_error"]=type(e).__name__+": "+str(e)[:160]
    result["completed_at"]=int(time.time())
    save_status(folder/"status.json",result)
    print(json.dumps(result,sort_keys=True))
    return not any(k.endswith("_error") for k in result)

class Tests(unittest.TestCase):
    def test_source(self):
        with self.assertRaises(ValueError):public_rows("https://example.com")
    def test_status(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"status.json";save_status(p,{"a":1});save_status(p,{"a":2})
            self.assertEqual(json.loads(p.read_text()),{"a":2})
    def test_due(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive.sqlite";now=int(time.time())
            self.assertTrue(archive_due(p,now))
            md.store(p,[dict(received_at=now,symbol="C-BTC-100-081226")])
            self.assertFalse(archive_due(p,now));self.assertTrue(archive_due(p,now+3600))
    def test_no_execution(self):
        with tempfile.TemporaryDirectory() as d:
            from unittest.mock import patch
            now=int(time.time());r=md.Tests().fixture()
            with patch(__name__+".public_rows",return_value=md.normalize([r],now)):
                self.assertTrue(scan(d))
            x=json.loads((Path(d)/"status.json").read_text())
            self.assertFalse(x["execution_enabled"]);self.assertFalse(x["account_verified"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--state-dir")
    a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.state_dir:p.error("dedicated state directory required")
    raise SystemExit(0 if scan(a.state_dir) else 1)
