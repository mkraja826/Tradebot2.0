import copy
import unittest
from unittest.mock import patch
from recover_trading.gold_v21_replay import replay
from recover_trading.gold_v2_mark_model import evaluate_mark
from recover_trading.gold_v2_mark_patterns import patterns
from recover_trading.gold_v2_entry_qa import explain
from test_gold_v2_mark_model import frame,NOW
from test_gold_v2_mark_patterns import base,bar


def snapshot():
    primary={str(sec):[[b.ts,b.o,b.h,b.l,b.c,b.volume] for b in frame(sec)] for sec in (300,900,3600)}
    return dict(as_of=NOW,primary=primary,peer=copy.deepcopy(primary),fine=copy.deepcopy(primary["300"]))


class ReplayTests(unittest.TestCase):
    def test_replay_does_not_read_future_candles_or_estimate_pnl(self):
        r=snapshot();expected=replay([r])
        future=[NOW+3600,100,1000,1,999,0]
        for source in (r["primary"],r["peer"]):
            for rows in source.values():rows.append(future)
        r["fine"].append(future)
        self.assertEqual(replay([r]),expected)
        self.assertFalse(expected["pnl_estimated"])
        self.assertFalse(expected["fills_simulated"])

    def test_chronology_and_timestamp_contract(self):
        r=snapshot()
        with self.assertRaises(ValueError):replay([r,r])
        r["as_of"]=float(NOW)
        with self.assertRaises(ValueError):replay([r])

    def test_soft_retest_keeps_technical_pattern_required(self):
        b=base()+[bar(21,102,105,101,104),bar(22,104,105,102,104)]
        self.assertNotIn(("mark_breakout_retest",1),patterns(b,{},higher=-1,mid=-1,atr=4))
        self.assertIn(("mark_breakout_retest",1),patterns(b,{},higher=-1,mid=-1,atr=4,soft_alignment=True))
        b[-1]=bar(22,104,105,103.1,104)
        self.assertNotIn(("mark_breakout_retest",1),patterns(b,{},higher=-1,mid=-1,atr=4,soft_alignment=True))

    def test_model_and_qa_agree_with_opt_in_and_quality_stays_hard(self):
        primary={sec:frame(sec) for sec in (300,900,3600)}
        report=evaluate_mark(primary,primary,primary[300],NOW,adaptive_entry=True)
        self.assertTrue(explain(primary,report)["matches_engine"])
        self.assertIn("entry_scoring",explain(primary,report))
        primary[3600]=[]
        result=evaluate_mark(primary,primary,primary[300],NOW,adaptive_entry=True)
        self.assertEqual(result["status"],"data_unusable")
        self.assertEqual(result["candidates"],[])
