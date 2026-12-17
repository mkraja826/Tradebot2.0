"""Execution bridge: injected offline transport only; no network or credentials."""
import unittest,tempfile
from pathlib import Path
from dataclasses import replace
from contextlib import closing
from research.gold_v23 import demo_execution as de,loss_recovery as lr
from research.gold_v23.arbitration import Candidate,FAMILIES
from research.gold_v23.market_features import Economics
from research.gold_v23.risk_allocation import RiskPolicy
from test_independent_strategy_matrix import scenarios,directed

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.scope=de.Scope("12345",777)
        self.c=next(scenarios());self.modes={f:"enabled" for f in FAMILIES}
        self.calls=[]
    def journal(self,name="test"):
        return de.Journal(self.root/("v23-execution-"+name+".sqlite"),self.scope)
    def fake(self,req):
        self.calls.append(req);return {"id":"fixture-ack"}
    def flat(self,c=None,now=None):
        c=c or self.c;f=c.features
        return de.Snapshot(self.scope,f.as_of if now is None else now,f.close,.01,.001,1000,1000,20,0,bid=f.bid,ask=f.ask,position_complete=True,orders_complete=True)
    def propose(self,j,c=None,s=None,modes=None):
        c=c or self.c;f=c.features;s=s or self.flat(c)
        return j.entry(f,Economics(.01,.001,10,10000,c.cost,0,0),(Candidate(c.module.FAMILY,f.boundary,c.setup),),s,
            RiskPolicy(.01,.2),lr.Memory(),modes=self.modes if modes is None else modes,now=f.as_of)
    def send(self,j,r,s,fn=None,**kw):
        return j.dispatch(r["command_id"],fn or self.fake,enabled=True,snapshot=s,now=s.at,modes=self.modes,**kw)
    def owner(self,j):
        with closing(j.connect(True)) as db:return j.state(db)["owner"]
    def owned(self,j,c=None,qty=None,terminal=True):
        c=c or self.c;s=self.flat(c);r=self.propose(j,c,s)
        self.assertEqual(r["status"],"prepared",r)
        self.assertEqual(self.send(j,r,s)["status"],"acknowledged")
        o=self.owner(j);p=o["plan"];q=p.contracts if qty is None else qty
        snap=replace(s,at=s.at+1,signed_size=p.side*q,entry_id=o["entry_id"],fill=p.entry,
            stop=p.stop,target=p.target,stop_id=111,target_id=222,bracket_size=q,mark_triggered=True,reduce_only_legs=True)
        receipt=de.EntryReceipt(self.scope,o["entry_id"],333,terminal,q,p.entry,.1)
        return snap,receipt,j.observe(snap,receipt,now=snap.at)
    def test_all_six_both_directions_entry_owner_and_native_stop(self):
        for c0 in scenarios():
            for side in (1,-1):
                c=directed(c0,side)
                with self.subTest(family=c.module.FAMILY,side=side):
                    name=c.module.FAMILY+str(side);j=self.journal(name)
                    snap,receipt,res=self.owned(j,c)
                    self.assertEqual(res["status"],"owned_open",res)
                    self.assertTrue(res["protected"])
                    self.assertEqual(self.calls[-1]["payload"]["side"],"buy" if side==1 else "sell")
                    j=self.journal(name);o=self.owner(j)
                    self.assertEqual((o["plan"].family,o["plan"].side),(c.module.FAMILY,side))
                    now=c.features.boundary+900
                    s=replace(snap,at=now,mark=c.trail.mark,bid=c.trail.mark-.01,ask=c.trail.mark+.01)
                    r=j.manage(s,c.trail,now=now,boundary=now)
                    self.assertEqual(r["status"],"prepared",r)
                    self.assertEqual(r["kind"],"update_stop")
                    self.assertEqual(r["request"]["payload"]["id"],111)
                    self.assertEqual(self.send(j,r,s)["status"],"acknowledged")
                    s=replace(s,at=now+1,stop=float(r["request"]["payload"]["stop_price"]))
                    self.assertEqual(j.observe(s,now=s.at)["status"],"owned_open")
                    self.assertEqual(self.owner(j)["stop"],s.stop)
    def test_default_disabled_and_no_double_dispatch(self):
        j=self.journal();s=self.flat();r=self.propose(j)
        self.assertEqual(j.dispatch(r["command_id"],self.fake)["status"],"execution_disabled")
        self.assertFalse(self.calls)
        self.assertEqual(self.send(j,r,s)["status"],"acknowledged")
        j=self.journal()
        self.assertEqual(self.send(j,r,s)["status"],"already_recorded_or_missing")
        self.assertEqual(len(self.calls),1)
    def test_stale_and_wrong_scope_dispatch(self):
        j=self.journal();s=self.flat();r=self.propose(j)
        for bad in (replace(s,scope=de.Scope("999",777)),replace(s,at=s.at+31),replace(s,mark=200),replace(s,available_margin=0)):
            self.assertNotEqual(self.send(j,r,bad)["status"],"acknowledged")
        self.assertFalse(self.calls)
        self.assertEqual(j.cancel_reserved(r["command_id"])["status"],"cancelled_before_attempt")
        self.assertIsNone(self.owner(j))
    def test_shadow_disabled_and_unowned_exposure(self):
        for mode in ("shadow","disabled"):
            j=self.journal(mode)
            r=self.propose(j,modes={f:mode for f in FAMILIES})
            self.assertNotEqual(r["status"],"prepared")
        j=self.journal();s=replace(self.flat(),signed_size=1,entry_id="external",fill=100)
        self.assertEqual(j.observe(s,now=s.at)["status"],"unowned_exposure")
        self.assertNotEqual(self.propose(j,s=s)["status"],"prepared")
    def test_transport_timeout_not_retried_and_flat_not_proof(self):
        j=self.journal();s=self.flat();r=self.propose(j)
        def timeout(req):self.calls.append(req);raise TimeoutError()
        self.assertEqual(self.send(j,r,s,timeout)["status"],"unknown")
        j=self.journal()
        self.assertEqual(j.observe(s,now=s.at)["status"],"entry_outcome_unconfirmed")
        self.assertEqual(self.send(j,r,s)["status"],"already_recorded_or_missing")
        self.assertEqual(len(self.calls),1)
        self.assertNotEqual(j.cancel_reserved(r["command_id"])["status"],"cancelled_before_attempt")
        receipt=de.EntryReceipt(self.scope,r["command_id"],333,True,0,None,None)
        self.assertEqual(j.observe(s,receipt,now=s.at)["status"],"terminal_no_fill")
    def test_partial_entry_requires_terminal_and_uses_actual_quantity(self):
        j=self.journal();s,r,res=self.owned(j,qty=1,terminal=False)
        self.assertEqual(res["status"],"entry_outcome_unconfirmed")
        self.assertEqual(j.observe(s,replace(r,terminal=True),now=s.at)["status"],"owned_open")
        self.assertEqual(self.owner(j)["owned_qty"],1)
        now=self.c.features.boundary+900;s=replace(s,at=now,mark=self.c.exit_update.mark,bid=self.c.exit_update.mark-.01,ask=self.c.exit_update.mark+.01)
        d=j.manage(s,self.c.exit_update,now=now,boundary=now)
        self.assertEqual(d["kind"],"close");self.assertEqual(d["request"]["payload"]["size"],1)
        self.assertTrue(d["request"]["payload"]["reduce_only"])
    def test_close_actual_fees_and_recovery_memory(self):
        j=self.journal();s,receipt,res=self.owned(j)
        now=self.c.features.boundary+900
        s=replace(s,at=now,mark=self.c.exit_update.mark,bid=self.c.exit_update.mark-.01,ask=self.c.exit_update.mark+.01)
        d=j.manage(s,self.c.exit_update,now=now,boundary=now)
        self.assertEqual(d["kind"],"close");self.assertTrue(d["request"]["payload"]["reduce_only"])
        self.send(j,d,s)
        flat=self.flat(now=now+1)
        ev=de.CloseEvidence(self.scope,s.entry_id,abs(s.signed_size),s.fill-1,.2,.01,True)
        self.assertEqual(j.observe(flat,close=ev,now=flat.at)["status"],"closed")
        j=self.journal();row=j.report()["closed"][0]
        self.assertAlmostEqual(row["net_usd"],-abs(s.signed_size)*.001-.31)
        self.assertIsNone(row["mfe_usd"])
        self.assertEqual(len(j.recovery_memory().reviews),1)
        self.assertIsNone(self.owner(j))
    def test_verified_flat_missing_attribution_is_warning(self):
        j=self.journal();s,_,_=self.owned(j)
        flat=self.flat(now=s.at+1)
        r=j.observe(flat,now=flat.at)
        self.assertEqual(r["status"],"flat_attribution_unverified")
        self.assertIsNone(j.report()["closed"][0]["net_usd"])
        self.assertFalse(j.recovery_memory().reviews)
        self.assertIsNone(self.owner(j))
    def test_partial_reduce_only_terminal_evidence(self):
        j=self.journal();s,_,_=self.owned(j)
        self.assertGreater(abs(s.signed_size),1)
        now=self.c.features.boundary+900
        s=replace(s,at=now,mark=self.c.exit_update.mark,bid=self.c.exit_update.mark-.01,ask=self.c.exit_update.mark+.01)
        d=j.manage(s,self.c.exit_update,now=now,boundary=now);self.send(j,d,s)
        q=abs(s.signed_size)-1
        after=replace(s,at=now+1,signed_size=q,bracket_size=q)
        self.assertEqual(j.observe(after,now=after.at)["status"],"close_outcome_unconfirmed")
        ev=de.ReductionReceipt(self.scope,d["command_id"],True,1,True)
        self.assertEqual(j.observe(after,now=after.at,reduction=ev)["status"],"owned_open")
        self.assertEqual(self.owner(j)["owned_qty"],q)
    def test_amendment_ack_not_verification(self):
        j=self.journal();s,_,_=self.owned(j);now=self.c.features.boundary+900
        s=replace(s,at=now,mark=self.c.trail.mark,bid=self.c.trail.mark-.01,ask=self.c.trail.mark+.01)
        d=j.manage(s,self.c.trail,now=now,boundary=now);self.send(j,d,s)
        self.assertEqual(j.observe(s,now=now)["status"],"amendment_outcome_unconfirmed")
        self.assertEqual(j.manage(s,self.c.trail,now=now,boundary=now)["status"],"owner_or_command_unconfirmed")
    def test_wrong_owner_and_missing_protective_evidence(self):
        j=self.journal();s,_,_=self.owned(j);now=self.c.features.boundary+900
        s=replace(s,at=now,mark=self.c.trail.mark,bid=self.c.trail.mark-.01,ask=self.c.trail.mark+.01)
        self.assertEqual(j.manage(replace(s,entry_id="foreign"),self.c.trail,now=now,boundary=now)["status"],"ownership_unconfirmed")
        self.assertEqual(j.manage(replace(s,reduce_only_legs=False),self.c.trail,now=now,boundary=now)["status"],"protective_orders_unverified")
    def test_scope_foreign_journal(self):
        j=self.journal()
        with self.assertRaises(ValueError):de.Journal(j.path,de.Scope("999",777))
        with self.assertRaises(ValueError):de.Journal(self.root/"v23-execution-live.sqlite",de.Scope("12345",777,"live"))

    def test_native_target_update_preserves_stop(self):
        j=self.journal();s,_,_=self.owned(j)
        now=self.c.features.boundary+900
        s=replace(s,at=now,mark=self.c.trail.mark,bid=self.c.trail.mark-.01,ask=self.c.trail.mark+.01)
        r=j.manage(s,self.c.trail,now=now,boundary=now);self.send(j,r,s)
        s=replace(s,at=now+1,stop=float(r["request"]["payload"]["stop_price"]))
        self.assertEqual(j.observe(s,now=s.at)["status"],"owned_open")
        now+=300;m=self.c.target_update
        s=replace(s,at=now,mark=m.mark,bid=m.mark-.01,ask=m.mark+.01)
        r=j.manage(s,m,now=now,boundary=now)
        self.assertEqual(r["kind"],"update_target")
        self.assertEqual(r["request"]["payload"]["id"],222)
        self.send(j,r,s)
        t=float(r["request"]["payload"]["stop_price"])
        self.assertEqual(j.observe(replace(s,at=now+1,target=t,stop=s.stop+.01),now=now+1)["status"],"amendment_outcome_unconfirmed")
        self.assertEqual(j.observe(replace(s,at=now+1,target=t),now=now+1)["status"],"owned_open")
        self.assertEqual(self.owner(j)["extensions"],1)
        self.assertEqual(self.owner(j)["stop"],s.stop)
    def test_changed_receipt_id_does_not_adopt(self):
        j=self.journal();s,r,_=self.owned(j,qty=1,terminal=False)
        bad=replace(r,order_id=444,terminal=True)
        self.assertEqual(j.observe(s,bad,now=s.at)["status"],"receipt_unconfirmed")
        self.assertFalse(self.owner(j)["entry_terminal"])
        self.assertEqual(j.observe(s,replace(r,terminal=True),now=s.at)["status"],"owned_open")
    def test_closed_loss_memory_blocks_repeat_setup(self):
        j=self.journal();s,_,_=self.owned(j)
        end=s.at+1;flat=self.flat(now=end)
        ev=de.CloseEvidence(self.scope,s.entry_id,abs(s.signed_size),s.fill-1,.2,.01,True)
        self.assertEqual(j.observe(flat,close=ev,now=end)["status"],"closed")
        j=self.journal()
        c=replace(self.c,features=replace(self.c.features,boundary=self.c.features.boundary+300,as_of=self.c.features.as_of+300))
        self.assertNotEqual(self.propose(j,c)["status"],"prepared")
        self.assertIsNone(self.owner(j))
    def test_legacy_binding_exact_scope_and_offline_contract(self):
        import sys
        from types import ModuleType
        from unittest.mock import patch
        from research.gold_v23.legacy_demo_transport import LegacyDemoTransport
        calls=[]
        class DeltaDemo:
            def wallet(self):return {"result":[{"asset_symbol":"USD","user_id":12345}]}
            def product(self,symbol):return {"symbol":symbol,"id":777}
            def _request(self,method,path,*,payload,auth):
                calls.append((method,path,payload,auth));return {"id":123}
        package=ModuleType("recover_trading");module=ModuleType("recover_trading.broker")
        module.DeltaDemo=DeltaDemo;module.DEMO_API="https://cdn-ind.testnet.deltaex.org"
        with patch.dict(sys.modules,{"recover_trading":package,"recover_trading.broker":module}):
            transport=LegacyDemoTransport(DeltaDemo(),self.scope)
            self.assertTrue(transport.account_product_check()["account_matches"])
            j=self.journal();s=self.flat();r=self.propose(j)
            self.assertEqual(transport.dispatch(j,r["command_id"],snapshot=s,now=s.at,modes=self.modes)["status"],"execution_disabled")
            self.assertFalse(calls)
            self.assertEqual(transport.dispatch(j,r["command_id"],snapshot=s,now=s.at,modes=self.modes,enabled=True)["status"],"acknowledged")
            self.assertEqual(len(calls),1)
            self.assertEqual(calls[0],("POST","/v2/orders",r["request"]["payload"],True))
            module.DEMO_API="https://live.invalid"
            with self.assertRaises(ValueError):transport.account_product_check()
    def test_transport_wire_allowlist(self):
        from research.gold_v23.legacy_demo_transport import check_wire
        j=self.journal();r=self.propose(j);req=r["request"]
        check_wire(req,self.scope.product_id)
        for bad in (req|{"path":"/v2/wallet/balances"},req|{"payload":req["payload"]|{"product_id":999}},
                    req|{"payload":req["payload"]|{"reduce_only":True}},req|{"method":"DELETE"}):
            with self.assertRaises(ValueError):check_wire(bad,self.scope.product_id)

    def test_missing_completion_flags_and_external_memory_warning(self):
        j=self.journal();s=self.flat();f=self.c.features
        self.assertNotEqual(self.propose(j,s=replace(s,orders_complete=False))["status"],"prepared")
        r=j.entry(f,Economics(.01,.001,10,10000,self.c.cost,0,0),(Candidate(self.c.module.FAMILY,f.boundary,self.c.setup),),
            s,RiskPolicy(.01,.2),None,modes=self.modes,now=f.as_of)
        self.assertEqual(r["status"],"prepared")
        self.assertIn("external_recovery_memory_invalid",[x["code"] for x in r["warnings"]])

    def test_expire_reserved_is_local_and_restart_safe(self):
        j=self.journal();s=self.flat();r=self.propose(j)
        self.assertEqual(j.expire_unattempted(now=s.at+30)["status"],"no_expired_reservation")
        j=self.journal()
        self.assertEqual(j.expire_unattempted(now=s.at+31)["status"],"expired_unattempted_reservation")
        self.assertIsNone(self.owner(j))
        self.assertFalse(j.report()["pending"])
        self.assertFalse(self.calls)
        self.assertEqual(self.send(j,r,s)["status"],"already_recorded_or_missing")

    def test_expiry_never_releases_unknown_attempt(self):
        j=self.journal();s=self.flat();r=self.propose(j)
        def fail(req):raise TimeoutError()
        self.assertEqual(self.send(j,r,s,fail)["status"],"unknown")
        j=self.journal()
        self.assertEqual(j.expire_unattempted(now=s.at+3600)["status"],"no_expired_reservation")
        self.assertIsNotNone(self.owner(j))
        self.assertTrue(j.report()["pending"])

    def test_fractional_closure_bound_survives_restart(self):
        from research.gold_v23.broker_observation import CurrentExposure
        j=self.journal();s,_,_=self.owned(j)
        at=s.at+1.75
        r=j.recognize_flat_closure(CurrentExposure(self.scope,at,0,()),expected_entry_id=s.entry_id,now=int(at))
        self.assertEqual(r["status"],"flat_attribution_unverified")
        j=self.journal()
        row=j.report()["closed"][0]
        self.assertEqual(row["closed_observed_at"],at)
        self.assertEqual(row["accounting_backlog"]["upper_bound"],at)
        self.assertIsNone(self.owner(j))
