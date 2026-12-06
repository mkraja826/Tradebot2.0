"""Offline closing fault-injection tests; no exchange or order transport.
Model evidence gaps separately from synthetic positions. Never manufacture a
fill from an acknowledgement or automatically repair a mismatch.
"""
import argparse,json,pathlib,tempfile,unittest
from execution_sim import Journal,Plan,fill,connection
from strategies import Leg

def open_fixture(path):
    plan=Plan("BTC","081226",(Leg("C",100,3,5),Leg("C",110,-3,2)))
    j=Journal(path,plan)
    j.append(fill("a","open_fill",0,3,5))
    j.append(fill("b","open_fill",1,3,2))
    j.append(dict(id="close-intent",kind="request_close"))
    return plan,j

def compare(j,observed,ack,independent_fills):
    """Read-only comparison of synthetic evidence; returns a diagnostic only."""
    state=j.recover()
    if ack not in ("unknown","cancelled","partial","filled"):raise ValueError("unknown fixture acknowledgement")
    if not isinstance(observed,list) or len(observed)!=len(j.plan.legs) or any(type(q) is not int for q in observed):raise ValueError("invalid fixture position map")
    expected=[q if l.qty>0 else -q for l,q in zip(j.plan.legs,state["remaining"])]
    if type(independent_fills) is not bool:raise ValueError("invalid evidence flag")
    reasons=[]
    if ack=="unknown":reasons.append("unresolved_acknowledgement")
    if observed!=expected:reasons.append("position_mismatch")
    if not independent_fills:reasons.append("fill_evidence_missing")
    if ack=="cancelled" and any(expected):reasons.append("terminal_cancelled_position_remains")
    if ack=="filled" and any(expected):reasons.append("claimed_completion_unreconciled")
    if ack=="partial" and not any(expected):reasons.append("partial_acknowledgement_conflict")
    return dict(mode="synthetic_close_reconciliation",phase=state["phase"],remaining=state["remaining"],
        expected=expected,observed=observed,reasons=reasons,review_required=bool(reasons),
        reconciled_flat=not reasons and state["phase"]=="closed" and not any(observed),
        execution_enabled=False,automatic_retry=False,actual_fills=False)

class FaultTests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.path=pathlib.Path(self.d.name)/"simulation.sqlite"
        self.plan,self.j=open_fixture(self.path)
    def restart(self):self.j=Journal(self.path,self.plan)
    def test_zero_fill_cancel(self):
        before=self.j.recover()
        r=compare(self.j,[3,-3],"cancelled",True)
        self.assertIn("terminal_cancelled_position_remains",r["reasons"])
        self.assertEqual(before,self.j.recover())
    def test_timeout(self):
        r=compare(self.j,[3,-3],"unknown",False)
        self.assertIn("unresolved_acknowledgement",r["reasons"])
        self.assertFalse(r["automatic_retry"])
    def test_lost_ack_with_position_change(self):
        r=compare(self.j,[3,-2],"unknown",False)
        self.assertIn("position_mismatch",r["reasons"]);self.assertFalse(r["reconciled_flat"])
    def test_partial_restart(self):
        e=fill("c","close_fill",1,1,2)
        before=self.j.append(e);self.restart()
        self.assertEqual(self.j.recover(),before)
        self.assertEqual(before["remaining"],[3,2])
        self.assertFalse(compare(self.j,[3,-2],"partial",True)["review_required"])
    def test_duplicate_late_receipt(self):
        e=fill("c","close_fill",1,1,2)
        before=self.j.append(e);self.restart()
        self.assertEqual(self.j.append(e),before)
    def test_conflicting_late_receipt(self):
        self.j.append(fill("c","close_fill",1,1,2));self.restart()
        before=self.j.recover()
        with self.assertRaises(ValueError):self.j.append(fill("c","close_fill",1,2,2))
        self.assertEqual(self.j.recover(),before)
    def test_protect_wing(self):
        self.j.append(fill("c","close_fill",1,1,2));self.restart()
        with self.assertRaises(ValueError):self.j.append(fill("d","close_fill",0,1,5))
        self.assertEqual(self.j.recover()["remaining"],[3,2])
    def test_excess_receipt(self):
        self.j.append(fill("c","close_fill",1,1,2));self.restart()
        with self.assertRaises(ValueError):self.j.append(fill("d","close_fill",1,3,2))
        self.assertEqual(self.j.recover()["remaining"],[3,2])
    def test_false_complete(self):
        r=compare(self.j,[3,-3],"filled",True)
        self.assertIn("claimed_completion_unreconciled",r["reasons"])
    def test_flat_without_receipts(self):
        r=compare(self.j,[0,0],"filled",False)
        self.assertFalse(r["reconciled_flat"])
        self.assertIn("fill_evidence_missing",r["reasons"])
    def test_late_confirmed_close(self):
        self.j.append(fill("c","close_fill",1,1,2))
        self.restart();self.j.append(fill("d","close_fill",1,2,2))
        self.restart();self.j.append(fill("e","close_fill",0,3,5))
        self.restart();r=compare(self.j,[0,0],"filled",True)
        self.assertTrue(r["reconciled_flat"])
        self.assertAlmostEqual(self.j.recover()["realized_pnl"],-.05)
    def test_tampered_receipt(self):
        with connection(self.path) as db:db.execute("UPDATE sim_receipts SET payload=? WHERE seq=1",("{}",))
        with self.assertRaises(ValueError):self.j.recover()
    def test_tampered_tail(self):
        with connection(self.path) as db:db.execute("DELETE FROM sim_receipts WHERE seq=3")
        with self.assertRaises(ValueError):self.j.recover()
    def test_no_transmission(self):
        r=compare(self.j,[3,-3],"unknown",False)
        self.assertFalse(r["execution_enabled"]);self.assertFalse(r["actual_fills"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if not a.self_test:p.error("synthetic tests only")
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(FaultTests)).wasSuccessful())
