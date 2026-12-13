"""Offline parity against the exact, pinned Gold V2.1 scorer, not a stub."""
import hashlib
import importlib.util
import itertools
import os
import subprocess
import types
from pathlib import Path
import unittest
from policy_preview import preview, RETAINED, NEW, EXCLUDED

BASELINE_BLOB = "6921d9db228bc3ceac46c521b1be9b304958563d"
DEFAULT = Path(__file__).resolve().parents[2] / "releases/gold-v22/source/recover_trading/gold_v21_scoring.py"


def load_scorer():
    # Keep the exact pinned implementation as the independent oracle.
    data=subprocess.check_output(['git','show',BASELINE_BLOB],cwd=DEFAULT.parents[4])
    digest=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    if digest != BASELINE_BLOB:raise AssertionError('baseline scorer blob mismatch')
    module=types.ModuleType('baseline_scorer');exec(compile(data,'baseline_scorer','exec'),module.__dict__)
    return module.score

SCORE = load_scorer()
spec=importlib.util.spec_from_file_location('candidate_scorer',DEFAULT)
CANDIDATE=importlib.util.module_from_spec(spec);spec.loader.exec_module(CANDIDATE)
FAMILIES = sorted(RETAINED)
DIRECTIONS = ("LONG", "SHORT")


def candidate(family, direction):
    return dict(family=family, direction=direction)


def policy(modes=("enabled",)*3):
    return dict(version="gold-v22-policy.1", revision=5,
                modes={**dict(zip(FAMILIES,modes)), **dict.fromkeys(NEW,"shadow")})


def report(rows, higher=1, mid=1, macro="observed"):
    return dict(symbol="XAUTUSD", status="observed", entry_policy="gold-v21-entry.1",
                features={3600:{"direction":higher},900:{"direction":mid}},
                macro_context=macro, candidates=rows)


class ActualScorerParity(unittest.TestCase):
    def test_exhaustive_retained_candidate_projection(self):
        pairs = list(itertools.product(FAMILIES,DIRECTIONS))
        noise = [candidate(f,d) for f in sorted(NEW|EXCLUDED) for d in DIRECTIONS]
        count = 0
        for modes in itertools.product(("enabled","shadow","paused"),repeat=3):
            p = policy(modes)
            for bits in itertools.product((False,True),repeat=6):
                rows = [candidate(f,d) for (f,d),on in zip(pairs,bits) if on]
                expected = [r for r in rows if p["modes"][r["family"]]=="enabled"]
                for higher,mid,macro in itertools.product((-1,0,1),(-1,0,1),("observed","missing")):
                    out = preview(report(rows+noise,higher,mid,macro),p,CANDIDATE.score)
                    self.assertEqual(out["score"], SCORE(report(expected,higher,mid,macro)))
                    self.assertEqual(out["execution_effect"],"none")
                    count += 1
        self.assertEqual(count,31104)

    def test_reporting_warning_does_not_change_score(self):
        r = report([candidate(FAMILIES[0],"LONG")]); p=policy()
        before = preview(r,p,SCORE)
        r["analytics"] = {"severity":"warning", "verified_net_pnl":None}
        self.assertEqual(preview(r,p,SCORE),before)
        self.assertTrue(before["score"]["eligible"])

    def test_invalid_timeframe_evidence_remains_ineligible(self):
        r=report([candidate(FAMILIES[0],"LONG")],higher=2)
        self.assertFalse(preview(r,policy(),SCORE)["score"]["eligible"])

    def test_duplicate_family_does_not_inflate_score(self):
        r = candidate(FAMILIES[0],"LONG")
        self.assertEqual(preview(report([r,r]),policy(),SCORE)["score"],
                         preview(report([r]),policy(),SCORE)["score"])

    def test_new_promotion_uses_identical_scoring_and_allocation(self):
        for family,direction,higher,mid,macro in itertools.product(NEW,DIRECTIONS,(-1,0,1),(-1,0,1),('missing','observed')):
            actual=CANDIDATE.score(report([candidate(family,direction)],higher,mid,macro))
            expected=SCORE(report([candidate(FAMILIES[0],direction)],higher,mid,macro))
            for side in DIRECTIONS:
                expected['directions'][side]['support']=[family if f==FAMILIES[0] else f for f in expected['directions'][side]['support']]
                expected['directions'][side]['opposing']=[family if f==FAMILIES[0] else f for f in expected['directions'][side]['opposing']]
            self.assertEqual(actual,expected)


if __name__=="__main__": unittest.main()
