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
        self.assertEqual(build(s)["evidence"]["status"],"unverified_runtime")

    def test_wrong_scope(self):
        s,r=fixture()
        for bad in [dict(account_scope="other"),dict(at=r["at"]+1),dict(release=dict(r["release"],source_commit="old"))]:
            with self.assertRaises(ValueError):view.summarize([dict(r,**bad)],s["account_scope"],s["as_of"])

    def test_storage(self):
        from research.gold_v23.decision_evidence import Store
        s,r=fixture()
        with tempfile.TemporaryDirectory() as td:
            store=Store(Path(td)/'evidence'/'scans.sqlite',reserve=0)
            def read():return view.read_evidence(s["account_scope"],s["as_of"],dict(dropped=4),store)
            self.assertEqual(read()["status"],"unavailable")
            self.assertFalse(store.path.exists())
            store.append(r)
            self.assertEqual(read()["status"],"observed")
            store.append(dict(r,schema="foreign"))
            s["evidence"]=read()
            self.assertEqual(s["evidence"]["status"],"unavailable")
            self.assertEqual(s["evidence"]["writer"]["dropped"],4)
            self.assertTrue(build(s)["scanner_fresh"])
