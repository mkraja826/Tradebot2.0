import unittest
from copy import deepcopy
from policy_preview import preview, RETAINED, NEW

A = "mark_trend_pullback"
B = "mark_volatility_expansion"


def policy():
    return dict(version="gold-v22-policy.1", revision=0,
                modes={**dict.fromkeys(RETAINED,"enabled"), **dict.fromkeys(NEW,"shadow")})


def report(*rows):
    return dict(symbol="XAUTUSD", status="observed", entry_policy="gold-v21-entry.1",
                candidates=[dict(family=f,direction=d) for f,d in rows])


def spy(r):
    return r["candidates"]


class PreviewTests(unittest.TestCase):
    def test_retained_projection(self):
        r=report((A,"LONG"))
        self.assertEqual(preview(r,policy(),spy)["score"],r["candidates"])
    def test_shadow_not_scored(self):
        r=preview(report((A,"LONG"),(B,"SHORT")),policy(),spy)
        self.assertEqual(r["score"],[dict(family=A,direction="LONG")])
        self.assertEqual(r["shadow"],[dict(family=B,direction="SHORT")])
    def test_paused_excluded(self):
        p=policy();p["modes"][A]="paused"
        self.assertEqual(preview(report((A,"LONG"),("mark_rsi_reversal","SHORT")),p,spy)["score"],[])
    def test_new_enabled_scored(self):
        p=policy();p["modes"][B]="enabled"
        self.assertEqual(preview(report((B,"LONG")),p,spy)["score"],[dict(family=B,direction="LONG")])
    def test_missing_family(self):
        p=policy();del p["modes"][A]
        self.assertEqual(preview(report(),p,spy)["status"],"invalid_policy")
    def test_invalid_family(self):
        self.assertEqual(preview(report(("unknown","LONG")),policy(),spy)["status"],"invalid_candidate")
    def test_bad_report(self):
        r=report();r["status"]="data_unusable"
        self.assertEqual(preview(r,policy(),spy)["status"],"invalid_report")
    def test_no_mutation_and_no_dispatch(self):
        r=report((A,"LONG"),(B,"SHORT"));p=policy();before=deepcopy((r,p))
        out=preview(r,p,spy)
        self.assertEqual((r,p),before)
        self.assertEqual(out["execution_effect"],"none")
    def test_cached_score_not_used(self):
        r=report((A,"LONG"));r["entry_scoring"]={"eligible":True}
        self.assertFalse(preview(r,policy(),lambda x:"entry_scoring" in x)["score"])
    def test_reporting_field_not_used_by_projection(self):
        r=report((A,"LONG"));baseline=preview(r,policy(),spy)
        r["analytics"]={"severity":"warning","verified_net_pnl":None}
        self.assertEqual(preview(r,policy(),spy),baseline)

if __name__=="__main__": unittest.main()
