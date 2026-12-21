import sys,unittest
from dataclasses import replace
from research.gold_v23.tests.test_independent_strategy_matrix import scenarios
from research.gold_v23.arbitration import Candidate
from research.gold_v23.market_features import Economics
from research.gold_v23.planner_diagnostics import explain,guards
from research.gold_v23.decision_evidence import record

class Reasons(unittest.TestCase):
    e=Economics(.01,.001,10,10000,.2,.1,0)
    def test_native_returns_unchanged(self):
        for case in scenarios():
            x=replace(case.setup,entry=-1)
            fn=case.module.plan
            self.assertTrue(guards(fn))
            before=fn(case.setup,**self.e.kwargs())
            self.assertIsNone(fn(x,**self.e.kwargs()))
            detail=explain(Candidate(case.module.FAMILY,600,x),self.e)
            self.assertEqual(detail["status"],"declined")
            self.assertIsNone(sys.getprofile())
            self.assertEqual(before,fn(case.setup,**self.e.kwargs()))
    def test_specific(self):
        case=next(iter(scenarios()))
        c=Candidate(case.module.FAMILY,600,replace(case.setup,adx15=17))
        r=explain(c,self.e)
        self.assertEqual((r["actual"],r["required"],r["distance"]),(17,20,3))
    def test_economics(self):
        case=next(iter(scenarios()))
        c=Candidate(case.module.FAMILY,600,replace(case.setup,structural_target=101))
        self.assertEqual(explain(c,self.e)["category"],"economics")
    def test_isolated_copy(self):
        event=dict(observed_at=3,status="no_enabled_opportunity",family_evaluations=[{"directions":[]}])
        row=record(event,{})
        row["families"][0]["directions"].append({})
        self.assertFalse(event["family_evaluations"][0]["directions"])
