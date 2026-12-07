"""Offline restart and crash-consistency verification for synthetic journals.
No network, account credentials, order transport or service changes.
"""
import argparse, json, os, pathlib, sqlite3, tempfile, unittest
from execution_sim import Journal, Plan, Simulator, fill, connection
from portfolio_stress import ASSETS, RECIPES, fixture

def cases():
    for asset in ASSETS:
        for recipe in RECIPES:
            _,legs=fixture(asset,recipe)
            yield asset,recipe,Plan(asset,"081226",legs)

def receipts(plan):
    # Artificial receipts at unchanged fixture premiums, not an execution plan.
    long=[i for i,l in enumerate(plan.legs) if l.qty>0]
    short=[i for i,l in enumerate(plan.legs) if l.qty<0]
    for phase,indices in (("open_fill",long+short),("close_fill",short+long)):
        if phase=="close_fill":yield dict(id="intent",kind="request_close")
        for i in indices:
            for part in range(abs(plan.legs[i].qty)):
                yield fill(f"{phase}-{i}-{part}",phase,i,1,plan.legs[i].premium,.001)

def require(condition,reason):
    if not condition:raise AssertionError(reason)

def crash(path,plan,event,commit):
    """Terminate a child before SQLite commit or after durable append."""
    pid=os.fork()
    if pid==0:
        try:
            j=Journal(path,plan)
            if commit:
                j.append(event)
                os._exit(74)
            with connection(path) as db:
                db.execute("BEGIN IMMEDIATE")
                sim=j._replay(db)
                require(sim.apply(event),"new fixture")
                j._insert(db,event)
                os._exit(73)
        except BaseException:os._exit(99)
    _,status=os.waitpid(pid,0)
    require(os.WIFEXITED(status) and os.WEXITSTATUS(status)==(74 if commit else 73),"child crash checkpoint")

def audit(folder,plan):
    path=folder/"journal.sqlite"
    reference=Simulator(plan)
    j=Journal(path,plan)
    events=list(receipts(plan))
    restarts=duplicates=conflicts=0
    phases=set()
    # First receipt rolled back at abrupt process exit.
    crash(path,plan,events[0],False)
    require(Journal(path,plan).recover()==reference.snapshot(),"uncommitted transaction survived")
    # First receipt committed before abrupt exit; caller did not get a response.
    crash(path,plan,events[0],True)
    for idx,e in enumerate(events):
        reference.apply(e)
        expected=reference.snapshot()
        j=Journal(path,plan)
        if idx==0:require(j.recover()==expected,"committed receipt lost")
        else:require(j.append(e)==expected,"append differs from reference")
        j=Journal(path,plan)
        require(j.recover()==expected,"restart replay differs")
        phases.add(expected["phase"])
        restarts+=1
        require(j.append(e)==expected,"duplicate altered state")
        duplicates+=1
        if "qty" in e:
            try:j.append(dict(e,qty=e["qty"]+1))
            except ValueError:conflicts+=1
            else:raise AssertionError("conflicting duplicate accepted")
        require(j.recover()==expected,"rejected receipt altered state")
        # Independent artificial signed positions match only when exact.
        signed=[q if l.qty>0 else -q for l,q in zip(plan.legs,expected["remaining"])]
        require(reference.reconcile(signed)["matches"],"matching fixture rejected")
        bad=signed[:];bad[0]+=1
        require(reference.reconcile(bad)["review_required"],"mismatch not detected")
    final=j.recover()
    require(final["phase"]=="closed" and not any(final["remaining"]),"synthetic residual")
    require(abs(final["realized_pnl"]+final["fees"])<1e-9,"fee accounting")
    # Delete a committed receipt in the disposable copy; recovery must fail.
    with connection(path) as db:
        db.execute("DELETE FROM sim_receipts WHERE seq=(SELECT MAX(seq) FROM sim_receipts)")
    try:Journal(path,plan).recover()
    except ValueError:pass
    else:raise AssertionError("deleted tail accepted")
    return dict(restarts=restarts,duplicates=duplicates,conflicts=conflicts,
        crash_checkpoints=2,mismatch_checks=restarts,tail_corruption_detected=True,
        phases=sorted(phases),closed=True)

def run():
    results=[]
    with tempfile.TemporaryDirectory(prefix="recover-offline-crash-") as tmp:
        for asset,recipe,plan in cases():
            folder=pathlib.Path(tmp)/(asset+"-"+recipe);folder.mkdir()
            results.append(dict(asset=asset,strategy=recipe,**audit(folder,plan)))
    return dict(mode="offline_synthetic_crash_audit",bundles=len(results),
        strategies=len(RECIPES),assets=list(ASSETS),
        restarts=sum(r["restarts"] for r in results),
        duplicate_checks=sum(r["duplicates"] for r in results),
        conflicting_receipts_rejected=sum(r["conflicts"] for r in results),
        abrupt_process_exit_checkpoints=sum(r["crash_checkpoints"] for r in results),
        mismatch_checks=sum(r["mismatch_checks"] for r in results),
        corrupt_tail_detected=sum(r["tail_corruption_detected"] for r in results),
        closed_bundles=sum(r["closed"] for r in results),
        phases=sorted({p for r in results for p in r["phases"]}),
        actual_fills=False,actual_margin_verified=False,execution_enabled=False)

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.r=run()
    def test_coverage(self):self.assertEqual(self.r["bundles"],16);self.assertEqual(self.r["strategies"],8)
    def test_restarts(self):self.assertEqual(self.r["restarts"],176)
    def test_duplicates(self):self.assertEqual(self.r["duplicate_checks"],176)
    def test_conflicts(self):self.assertEqual(self.r["conflicting_receipts_rejected"],160)
    def test_crash(self):self.assertEqual(self.r["abrupt_process_exit_checkpoints"],32)
    def test_mismatch(self):self.assertEqual(self.r["mismatch_checks"],176)
    def test_tail(self):self.assertEqual(self.r["corrupt_tail_detected"],16)
    def test_closed(self):self.assertEqual(self.r["closed_bundles"],16)
    def test_phases(self):self.assertEqual(set(self.r["phases"]),{"opening_longs","opening_shorts","active","closing_shorts","closing_longs","closed"})
    def test_boundary(self):
        self.assertFalse(self.r["actual_fills"]);self.assertFalse(self.r["actual_margin_verified"]);self.assertFalse(self.r["execution_enabled"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--run",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.run:p.error("offline fixtures only")
    print(json.dumps(run(),allow_nan=False))
