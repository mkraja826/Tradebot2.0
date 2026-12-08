import copy
import unittest
from recover_trading.gold_v21_scoring import score, shadow_score, VERSION
from datetime import datetime, timezone, timedelta
from recover_trading.gold_v2_mark_entry import plan_mark
from test_gold_v2_mark_entry import envelope
from test_gold_v2_hybrid import ticker,NOW
from test_gold_v2_entry_adapter import PRODUCT,WALLET,ReadBroker
from recover_trading.gold_v2_mark_entry import prepare_mark


def report(higher=0,mid=0):
    r=envelope()["mark_report"]
    r.update(entry_policy=VERSION,status="observed",features={3600:{"direction":higher},900:{"direction":mid}})
    r["candidates"][0]["family"]="mark_range_rejection"
    return r


class ScoringTests(unittest.TestCase):
    def test_independent_countertrend_strategy_is_eligible(self):
        s=score(report(-1,-1))
        self.assertTrue(s["eligible"])
        self.assertEqual(s["directions"]["LONG"]["components"]["timeframe_confirmation"],-10)
        self.assertEqual(s["directions"]["LONG"]["components"]["strategy_conflict"],0)
        self.assertEqual(s["allocation_fraction"],"0.05")

    def test_conflict_is_separate_and_duplicate_families_do_not_vote(self):
        r=report();r["candidates"].append(dict(r["candidates"][0],family="mark_rsi_reversal",direction="SHORT"))
        s=score(r)
        self.assertFalse(s["eligible"])
        self.assertEqual(s["reason"],"directional_margin_below_minimum")
        self.assertEqual(s["directions"]["LONG"]["components"]["strategy_conflict"],-12)
        r["candidates"]*=5
        self.assertEqual(score(r),s)

    def test_multiple_confirmations_optional_and_sizing_tiers(self):
        r=report(-1,-1)
        self.assertEqual(score(r)["allocation_fraction"],"0.05")
        r["features"]={3600:{"direction":0},900:{"direction":0}}
        self.assertEqual(score(r)["allocation_fraction"],"0.10")
        r["features"]={3600:{"direction":1},900:{"direction":1}}
        r["candidates"] += [dict(r["candidates"][0],family=f) for f in ("mark_breakout_retest","mark_swing_continuation")]
        self.assertEqual(score(r)["allocation_fraction"],"0.20")
        self.assertEqual(score(r)["directions"]["LONG"]["score"],80)
        r["macro_context"]="observed"
        self.assertEqual(score(r)["allocation_fraction"],"0.20")

    def test_missing_macro_is_neutral_not_veto(self):
        r=report();missing=score(r);r["macro_context"]="observed"
        self.assertTrue(missing["eligible"])
        self.assertEqual(score(r)["directions"]["LONG"]["score"],missing["directions"]["LONG"]["score"])
        self.assertEqual(missing["directions"]["LONG"]["components"]["missing_macro"],0)

    def test_unusable_unknown_and_invalid_evidence_fail_closed(self):
        r=report()
        for patch in ({"status":"data_unusable"},{"symbol":"BTCUSD"},{"entry_policy":"unknown"},
                      {"macro_context":"invented"},{"features":{}},{"candidates":[{"family":"invented","direction":"LONG"}]}):
            with self.subTest(patch=patch):self.assertFalse(score(dict(r,**patch))["eligible"])
        r["features"][3600]["direction"]=True
        self.assertFalse(score(r)["eligible"])

    def test_planner_requires_opt_in_and_recomputes_forged_score(self):
        r=envelope();r["mark_report"]=report(-1,-1)
        r["mark_report"]["entry_scoring"]={"eligible":True,"allocation_fraction":"1"}
        args=dict(reference_pid=1,allocation_fraction=.2,now=NOW)
        self.assertEqual(plan_mark(r,ticker(1,100),ticker(42,110),PRODUCT,WALLET,**args)["status"],"adaptive_entry_not_enabled")
        original=copy.deepcopy(r)
        result=plan_mark(r,ticker(1,100),ticker(42,110),PRODUCT,WALLET,adaptive_entry=True,**args)
        self.assertEqual(result["status"],"proposed")
        self.assertEqual(result["allocation_fraction_requested"],.05)
        self.assertEqual(result["proposal"]["leverage"],20)
        self.assertEqual(r,original)
        args["allocation_fraction"]=.02
        self.assertEqual(plan_mark(r,ticker(1,100),ticker(42,110),PRODUCT,WALLET,adaptive_entry=True,**args)["allocation_fraction_requested"],.02)
        args["allocation_fraction"]=2
        with self.assertRaises(ValueError):
            plan_mark(r,ticker(1,100),ticker(42,110),PRODUCT,WALLET,adaptive_entry=True,**args)

    def test_existing_exposure_and_stale_quotes_still_block(self):
        class Open(ReadBroker):
            def positions(self,pid):return [{"product_id":pid,"size":1}]
        r=envelope();r["mark_report"]=report()
        result,_=prepare_mark(Open(),r,ticker(1,100),reference_pid=1,expected_gold_account="123",
                             allocation_fraction=.2,clock=lambda:NOW,adaptive_entry=True)
        self.assertEqual(result["status"],"existing_exposure")
        result=plan_mark(r,ticker(1,100),ticker(42,110,NOW-31),PRODUCT,WALLET,
                        reference_pid=1,allocation_fraction=.2,now=NOW,adaptive_entry=True)
        self.assertEqual(result["status"],"quote_unavailable")


class MacroShadowTests(unittest.TestCase):
    def snapshots(self, dollar_change=-1, yield_change=-0.1):
        today = datetime(2026, 12, 8, tzinfo=timezone.utc)
        cutoff = today.timestamp()
        def rows(start, change):
            return [{"date": (today-timedelta(days=6-i)).date().isoformat(),
                     "value": start+change*i/5} for i in range(6)]
        def item(series):
            return {"status":"ready","observed_at":cutoff-60,
                    "macro_history":{"source":"fred_daily_as_observed","series":series}}
        refs = {"broad_dollar":item({"DTWEXBGS":rows(100,dollar_change)}),
                "yields":item({"DGS10":rows(4,0),"DFII10":rows(2,yield_change)})}
        return cutoff, refs

    def test_directional_votes_are_shadow_only(self):
        for dollar, yield_change, points in ((-1,-.1,10),(-1,0,5),(0,0,0),
                (-1,.1,0),(1,0,-5),(1,.1,-10)):
            with self.subTest(points=points):
                cutoff,refs=self.snapshots(dollar,yield_change)
                r=report();r["as_of"]=cutoff
                before=copy.deepcopy(r)
                result=shadow_score(r,refs)
                self.assertEqual(result["execution_effect"],"none")
                self.assertEqual(result["macro_points_long"],points)
                self.assertEqual(result["shadow_scoring"]["directions"]["LONG"]["score"],60+points)
                self.assertEqual(score(r)["directions"]["LONG"]["score"],60)
                r["candidates"][0]["direction"]="SHORT"
                self.assertEqual(shadow_score(r,refs)["shadow_scoring"]["directions"]["SHORT"]["score"],60-points)
                self.assertEqual(before["as_of"],r["as_of"])

    def test_stale_future_partial_and_unknown_source_are_neutral(self):
        cutoff,refs=self.snapshots();r=report();r["as_of"]=cutoff
        cases=[{}, {"broad_dollar":refs["broad_dollar"]}]
        for stamp in (cutoff+1,cutoff-22201):
            bad=copy.deepcopy(refs);bad["yields"]["observed_at"]=stamp;cases.append(bad)
        bad=copy.deepcopy(refs);bad["yields"]["macro_history"]["source"]="unknown";cases.append(bad)
        for case in cases:
            result=shadow_score(r,case)
            self.assertEqual(result["macro_status"],"missing")
            self.assertEqual(result["shadow_scoring"],result["neutral_scoring"])

    def test_macro_cannot_create_candidate(self):
        cutoff,refs=self.snapshots();r=report();r["as_of"]=cutoff;r["candidates"]=[]
        self.assertFalse(shadow_score(r,refs)["shadow_scoring"]["eligible"])
