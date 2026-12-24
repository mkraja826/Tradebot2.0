import unittest,tempfile
from pathlib import Path
from unittest.mock import Mock
from . import test_reporting as tests, evidence_view as view
from .contract import build,validate,FAMILIES
from .check_interfaces import page
from .analytics import metrics
from .admin_view import health


def fixture():
    s=tests.sample()
    now=s['as_of']
    r=dict(at=now,schema="gold-evidence.1",account_scope=s["account_scope"],boundary=now-100,
        release=s["projection"]["runtime"]["release_identity"],
        families=[dict(family=FAMILIES[0],status="evaluated",directions=[
            dict(side=1,reason="strategy_declined",decisive=dict(condition="test",actual=3,required=4,distance=1))]),
            dict(family=FAMILIES[-1],status="feature_evidence_unavailable")],
        continuity=dict(status="observed",missing_tape=[now-600],missing_candles=[],sources={}),
        anomaly=dict(status="observed",start=now-400,flags=["long_wick"]),cost=dict(spread=.1,entry_key="private"),
        management=dict(family=FAMILIES[0],initial_stop=100,initial_target=200,command="private"))
    return s,r


class Tests(unittest.TestCase):
    def test_interfaces(self):
        s,r=fixture()
        v=view.summarize([r,dict(r,at=r["at"]-1)],s["account_scope"],s["as_of"])
        s["evidence"]=v
        d=validate(build(s),s['as_of'])
        self.assertEqual(page(d)[1]['evidence'],v)
        self.assertEqual(health({},Mock(),reader=lambda:d)['reporting'],metrics(d))
        self.assertEqual(metrics(d)['evidence'],v)
        self.assertNotIn('private',str(v))
        self.assertEqual(len(v["anomalies"]),1)
        t=v["families"][FAMILIES[0]]
        self.assertEqual((t["declines"],t["unique"]),(2,1))
        self.assertEqual(v["families"][FAMILIES[-1]]["missing"],2)

    def test_stale(self):
        s,r=fixture()
        s["evidence"]=view.summarize([r],s["account_scope"],s["as_of"]+61)
        self.assertEqual(build(s)["evidence"]["status"],"stale")
        s["projection"]["runtime_connected"]=False
        self.assertEqual(build(s)["evidence"]["reason"],"unverified_runtime")

    def test_wrong_scope(self):
        s,r=fixture()
        for bad in [dict(account_scope="other"),dict(at=r["at"]+1),dict(release=dict(r["release"],source_commit="old"))]:
            with self.assertRaises(ValueError):view.summarize([dict(r,**bad)],s["account_scope"],s["as_of"])

    def test_retry_streak(self):
        s,r=fixture()
        now=r["at"]
        retries=[dict(r,at=now-i*15,families=[],continuity={},anomaly={},cost=None,management={},
                      cost_warning="private",management_warning="private") for i in range(100)]
        old=dict(r,at=now-7200,continuity=dict(r["continuity"],opening_range="outside_window"))
        v=view.summarize(retries+[old],s["account_scope"],now)
        self.assertEqual(v["status"],"current")
        self.assertEqual(v["sections"]["continuity"],view.stamp(now-7200,now))
        self.assertEqual(v["anomaly_status"],"stale")
        self.assertEqual(v["sections"]["management"],view.stamp(None,now,100))
        self.assertEqual(v["sections"]["quote"]["failures"],100)
        self.assertNotIn("private",str(v))
        self.assertEqual(v["families"][FAMILIES[-1]]["outside_window"],1)
        self.assertEqual(v["families"][FAMILIES[-1]]["missing"],0)
        s["evidence"]=v
        d=validate(build(s),now)
        for projection in (page(d)[1],health({},Mock(),reader=lambda:d)["reporting"],metrics(d)):
            self.assertEqual(projection["evidence"],v)

    def test_ages(self):
        for age,want in ((-1,"unavailable"),(30,"current"),(31,"delayed"),(60,"delayed"),(61,"stale")):
            self.assertEqual(view.stamp(100,100+age)["status"],want)

    def test_storage(self):
        from research.gold_v23.decision_evidence import Store
        s,r=fixture()
        with tempfile.TemporaryDirectory() as td:
            store=Store(Path(td)/'evidence'/'scans.sqlite',reserve=0)
            def read():return view.read_evidence(s["account_scope"],s["as_of"],dict(dropped=4),store)
            self.assertEqual(read()["status"],"unavailable")
            self.assertFalse(store.path.exists())
            store.append(r)
            self.assertEqual(read()["status"],"current")
            import os
            if os.name=="posix":
                store.path.chmod(0o644)
                self.assertEqual(read()["reason"],"untrusted_storage")
                store.path.chmod(0o600)
            store.append(dict(r,schema="foreign"))
            s["evidence"]=read()
            self.assertEqual(s["evidence"]["status"],"unavailable")
            self.assertEqual(s["evidence"]["writer"]["dropped"],4)
            self.assertTrue(build(s)["scanner_fresh"])
