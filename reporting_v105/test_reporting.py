"""Offline fixture tests, no service management or exchange client."""
from copy import deepcopy
from pathlib import Path
import json
import tempfile
import time
import unittest
from unittest.mock import Mock
from . import admin_view,analytics,contract,publish,research_job
from .check_interfaces import page,Registry
from .contract import build,validate,FAMILIES,COMMIT,MANIFEST


def sample():
    now=int(time.time())
    mode={k:{"mode":"enabled","risk_percent":70} for k in FAMILIES}
    acct=dict(observed_at=now,signed_contracts=0,orders_complete=True,position_complete=True)
    runtime=dict(engine_version="Gold V1.0.6",observed_at=now,status="no_enabled_opportunity",
        lifecycle="flat_observed",policy_revision=0,account=acct,market=dict(observed_at=now),
        decisions=[dict(family=k,status="evaluated") for k in mode],
        release_identity=dict(source_commit=COMMIT,manifest_sha256=MANIFEST,loaded_source_verified=True))
    trade=dict(family=FAMILIES[0],accounting="verified_as_observed",entry_at=now-400,closed_at=now-.75,
               net_usd=8.75,fees_usd=1.75,funding_usd=-.5,gross_usd=10,exit_reason="manual")
    projection=dict(runtime=runtime,runtime_connected=True,version="gold-v23-operational-projection.1",
                    execution_effect="none",trades=[trade],warnings=[],accounting_pending=0,
                    undated_unattributed=0,position=None)
    return dict(as_of=now,symbol="XAUTUSD",account_scope="0"*64,environment="delta_india_demo",
            policy=dict(version="gold-v23-control.1",symbol="XAUTUSD",environment="delta_india_demo",revision=0,settings=mode),
            projection=projection)


class Tests(unittest.TestCase):
    def setUp(self):
        self.s=sample()
        self.d=self.s["projection"]
        self.r=self.d["runtime"]
        self.a=self.r["account"]

    def test_flat(self):
        d=validate(build(self.s))
        self.assertEqual((d["position_state"],d["orders"]["count"]),("flat",0))
        self.assertTrue(d["scanner_fresh"])

    def test_unauthorized(self):
        for method in ("POST","GET"):
            self.assertEqual(page(build(self.s),False,method)[0],403)
        self.assertEqual(page(build(self.s),host="foreign.invalid")[0],403)
        self.assertEqual(page(build(self.s),True,"POST")[0],405)

    def test_stale(self):
        d=build(self.s)
        with self.assertRaises(ValueError):validate(d,self.s["as_of"]+61)
        self.r["observed_at"]-=61
        d=build(self.s)
        self.assertIsNone(d["controller"])
        self.assertEqual(d["position_state"],"unknown")
        self.assertEqual(d["performance"]["closed"],1)

    def test_missing(self):
        self.d["runtime"]=None
        s=build(self.s)
        self.assertFalse(s["scanner_fresh"])
        self.assertIsNone(s["orders"]["count"])
        self.assertEqual(page(None)[0],503)
        self.assertIsNone(publish.safe(lambda:json.loads("!")))

    def test_wrong_release_and_malformed(self):
        self.r["release_identity"]["source_commit"]="a"*40
        self.assertFalse(build(self.s)["runtime_fresh"])
        for field in ("symbol","environment","account_scope"):
            with self.assertRaises(ValueError):build(dict(self.s,**{field:"unsupported"}))
        self.s["policy"]["settings"].pop(FAMILIES[1])
        with self.assertRaises(ValueError):build(self.s)

    def test_fee_funding_manual_closure(self):
        doc=build(self.s)
        self.assertEqual(doc["performance"]["net_usd"],8.75)
        self.assertEqual(doc["trades"][0]["exit_reason"],"manual")
        self.assertTrue(doc["performance"]["latest_exit"].endswith(".250000Z"))
        self.d["trades"][0]["funding_usd"]=None
        self.assertIsNone(build(self.s)["performance"]["net_usd"])

    def test_bad_net_is_advisory(self):
        self.d["trades"][0]["fees_usd"]=0
        d=build(self.s)
        self.assertIn("unverified_closed_trade",d["warnings"])
        self.assertTrue(d["runtime_fresh"])
        self.assertEqual(d["performance"]["closed"],0)

    def test_unverified_ownership(self):
        self.d["trades"][0]["family"]="old_strategy"
        self.assertFalse(build(self.s)["trades"])
        self.a["signed_contracts"]=4
        self.d["position"]=dict(family=FAMILIES[0],side=-1,contracts=4)
        d=build(self.s)
        self.assertIsNone(d["position"])
        self.assertEqual(d["position_state"],"long")

    def test_partial_fill_then_bracket(self):
        self.r.update(status="holding",lifecycle="owned_open")
        self.a["signed_contracts"]=-4
        self.d["position"]=dict(family=FAMILIES[0],side=-1,contracts=4,stop=20,target=10,
                                terminal_entry=False,pending_command=True)
        self.assertIsNone(build(self.s)["orders"]["legs"])
        self.d["position"].update(terminal_entry=True,pending_command=False)
        self.assertEqual(build(self.s)["orders"]["legs"][0]["side"],"buy")
        self.r["warnings"]=["protective_orders_unverified"]
        self.assertIsNone(build(self.s)["orders"]["legs"])

    def test_delayed_closure(self):
        self.d["trades"]=[]
        self.d["accounting_pending"]=1
        self.assertEqual(build(self.s)["pending"],1)
        self.assertIsNone(build(self.s)["performance"]["net_usd"])
        self.assertEqual(build(self.s)["controller"],"no_enabled_opportunity")

    def test_duplicate_fills_do_not_add_exits(self):
        # Only uniquely keyed closed journal entries are counted. Wallet and
        # management streams may contain repeated prints with the same stamp.
        self.s["wallet"]=dict(status="signed_wallet_and_postings_observed",account_identity_matches_engine=True,
                              generated=self.s["as_of"],transactions=[{"amount":-1.75}]*2)
        self.d["movements"]=[dict(action="entry")]*2
        a=build(self.s)
        self.assertEqual(build(self.s),a)
        self.assertEqual((a["performance"]["fees_usd"],a["performance"]["closed"]),(1.75,1))

    def test_market_and_wallet_lag_independent(self):
        self.r["market"]["observed_at"]-=91
        self.s["wallet"]=dict(status="signed_wallet_and_postings_observed",account_identity_matches_engine=False,generated=self.s["as_of"])
        d=build(self.s)
        self.assertFalse(d["scanner_fresh"])
        self.assertIsNone(d["wallet"])
        self.assertTrue(d["runtime_fresh"])

    def test_legacy_family_stays_separate(self):
        t=dict(strategy="mark_legacy",pnl_check="gross_minus_fees_matches",closed=self.s["as_of"]-600,
               gross_pnl="10",fees="1.2",net_before_funding="8.8")
        self.s["archive"]=dict(trades=[t,dict(t,fees="5")],basis="net_before_funding")
        d=build(self.s)
        self.assertEqual(d["archive"]["trades"],[t])
        self.assertEqual(d["performance"]["closed"],1)
        self.assertNotIn("mark_legacy",d["modes"])
        self.assertIn("legacy_attribution_unverified",d["warnings"])

    def test_immutable_digest(self):
        d=build(self.s)
        d["performance"]["closed"]=3
        with self.assertRaises(ValueError):validate(d)

    def test_admin_exact_checks(self):
        manager=Mock()
        v=dict(action="gold_postdeploy_verify",commit_sha=COMMIT,manifest_sha256=MANIFEST,environment="demo",
               symbol="XAUTUSD",operation_authorized=False,execution_effect="none",status="observed",
               observed_at=self.s["as_of"],checks={k:True for k in admin_view.CHECKS})
        for change in ({},{"action":"gold_resume"},{"observed_at":0},{"checks":{}},{"operation_authorized":True}):
            manager.inspect.return_value=dict(v,**change)
            d=admin_view.health({},manager,lambda:build(self.s))
            self.assertFalse(d["operation_authorized"])
            self.assertEqual(d["execution_readiness"]=="postconditions_verified",not change)
        manager.request.assert_not_called()
        manager.execute.assert_not_called()

    def test_historical_check_is_preserved(self):
        a=dict(status="backend_unavailable_or_unverified",checks={},commit_sha=COMMIT,manifest_sha256=MANIFEST)
        r=admin_view.reconciliation(a,lambda:build(self.s))
        self.assertEqual((r["status"],r["checks"]),(a["status"],{}))
        self.assertTrue(r["reconciliation_warning"])

    def test_isolated_research(self):
        for job in research_job.JOBS:
            fn=Mock(return_value={"status":"observed"})
            research_job.run(job,fn)
            self.assertEqual(fn.call_args.args[-2],"XAUTUSD")
            self.assertEqual(fn.call_count,1)

    def test_reader_files(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp).resolve()/"snapshot"
            self.assertIsNone(publish.safe(lambda:publish.read(p)))
            publish.publish(build(self.s),p)
            self.assertEqual(publish.read(p)["position_state"],"flat")
            p.write_bytes(b"{}")
            self.assertIsNone(publish.safe(lambda:publish.read(p)))
