"""M27 isolated shadow state, native strategies and recovery regression."""
import unittest,tempfile,sqlite3,json
from pathlib import Path
from dataclasses import replace
from contextlib import closing
from research.gold_v23 import shadow_trading as sh, historical_backtest as bt
from research.gold_v23.contracts import Decision
from test_historical_backtest import config,bar,fixture_bars,FixtureAdapter
from test_independent_strategy_matrix import scenarios,directed

class ShadowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.c=config()
        self.case=next(scenarios())
    def make(self,case=None,name="test",cf=None,**kw):
        case=case or self.case
        return sh.Shadow(self.root/("shadow-"+name+".sqlite"),
            **(dict(account_id="demo-shadow",config=cf or self.c,source="synthetic",
                mode="archive",adapter_factory=lambda:FixtureAdapter(case))|kw))
    def row(self,s,case=None):
        return next(x for x in s.report()["strategies"] if x["family"]==(case or self.case).module.FAMILY)
    def feed(self,s,rows):
        for b in rows:self.assertEqual(s.ingest(b,observed_at=b.end)["status"],"processed")
    def test_all_six_both_directions_persisted(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side);name=c.module.FAMILY+str(side)
                with self.subTest(name=name):
                    p,rows=fixture_bars(c)
                    s=self.make(c,name)
                    self.feed(s,rows[:1])
                    self.assertIsNotNone(self.row(s,c)["pending_signal"])
                    # Nested native setup types (including ORB dates) survive restart.
                    s=self.make(c,name)
                    self.feed(s,rows[1:])
                    s=self.make(c,name)
                    row=self.row(s,c);self.assertEqual(row["trades"],1)
                    trade=row["trade_history"][0]
                    self.assertEqual((trade["side"],trade["version"]),(side,p.version))
                    self.assertEqual(trade["exit_reason"],"target")
                    self.assertEqual(trade["loss_classification"],"win")
                    self.assertGreater(trade["net_usd"],0)
                    json.dumps(s.report(),allow_nan=False)
    def test_all_six_native_adaptive_stop_restart(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side);name=c.module.FAMILY+str(side)
                with self.subTest(name=name):
                    p,rows=fixture_bars(c,trail=True)
                    s=self.make(c,name)
                    self.feed(s,rows[:-1])
                    active=self.row(s,c)["open_position"]
                    self.assertIsNotNone(active)
                    self.assertTrue(active["amendments"])
                    s=self.make(c,name);self.assertEqual(self.row(s,c)["open_position"],active)
                    self.feed(s,rows[-1:])
                    trade=self.row(s,c)["trade_history"][0]
                    self.assertGreater(side*(trade["final_stop"]-trade["initial_stop"]),0)
                    self.assertEqual(trade["closed_at"],rows[-1].end)
    def test_duplicate_conflict_gap_and_future(self):
        s=self.make();_,rows=fixture_bars(self.case)
        self.feed(s,rows[:1]);before=s.report()
        self.assertEqual(s.ingest(rows[0],observed_at=rows[0].end)["status"],"duplicate")
        for b,at in ((replace(rows[0],volume=999),rows[0].end),
                     (replace(rows[1],start=rows[1].start+300),rows[1].end+300),
                     (rows[1],rows[1].end-1)):
            r=s.ingest(b,observed_at=at)
            self.assertEqual(r["status"],"not_processed")
            self.assertTrue(all(w["severity"]=="warning" for w in r["warnings"]))
        self.assertEqual(s.report(),before)
        self.feed(s,rows[1:])
        self.assertEqual(self.row(s)["trades"],1)
    def test_fee_funding_and_ambiguous_stop(self):
        c=replace(self.c,commission_bps=1.1,half_spread_bps=.25,slippage_bps=.5,funding_bps_per_8h=1.)
        s=self.make(cf=c);_,rows=fixture_bars(self.case,ambiguous=True)
        self.feed(s,rows)
        r=self.row(s)["trade_history"][0]
        self.assertEqual(r["exit_reason"],"ambiguous_stop_first")
        self.assertAlmostEqual(r["net_usd"],r["gross_usd"]-r["fees_usd"]-r["funding_usd"])
        self.assertGreater(r["fees_usd"],0);self.assertGreater(r["funding_usd"],0)
        self.assertGreater(r["modeled_adverse_execution_usd"],0)
        self.assertEqual(r["loss_classification"],"protective_stop_loss")
    def test_open_position_not_forced_closed(self):
        s=self.make();p,rows=fixture_bars(self.case)
        self.feed(s,(rows[0],bar(rows[1].start,p.entry)))
        row=self.row(s);self.assertEqual(row["trades"],0)
        self.assertIsNotNone(row["open_position"]);self.assertIsNone(row["net_usd"])
        self.assertEqual(self.make().report(),s.report())
    def test_native_target_effective_next_bar(self):
        p,rows=fixture_bars(self.case);t=rows[1].start
        case=self.case
        class A(FixtureAdapter):
            def manage(self,f,h,a,c):return Decision("update_target","nearer",target=p.entry+2)
        s=self.make(adapter_factory=lambda:A(case))
        self.feed(s,(rows[0],bar(t,p.entry,p.entry+3,p.entry,p.entry+1)))
        self.assertEqual(self.row(s)["open_position"]["position"]["current_target"],p.entry+2)
        self.assertEqual(self.row(s)["trades"],0)
        self.feed(s,(bar(t+300,p.entry+1,p.entry+2,p.entry+1,p.entry+2),))
        self.assertEqual(self.row(s)["trade_history"][0]["closed_at"],t+600)
    def test_retention_native_priority_and_overlay(self):
        p,rows=fixture_bars(self.case);t=rows[1].start;case=self.case
        s=self.make(adapter_factory=lambda:FixtureAdapter(case,management=False))
        self.feed(s,(rows[0],bar(t,p.entry),bar(t+300,p.entry,p.entry+7,p.entry,p.entry+7)))
        row=self.row(s)
        self.assertEqual(row["retention_updates"],1)
        stop=row["open_position"]["position"]["current_stop"]
        self.assertGreater(stop,p.entry)
        self.feed(s,(bar(t+600,p.entry+7,p.entry+7,stop,stop),))
        trade=self.row(s)["trade_history"][0]
        self.assertGreater(trade["net_usd"],0)
        self.assertGreater(trade["close_sample_peak_net_usd"],trade["net_usd"])
        self.assertEqual(trade["amendments"][0][-1],"shadow_profit_retention")
    def test_repeat_loss_and_reduced_fresh_risk(self):
        p,rows=fixture_bars(self.case);t=rows[1].start;case=self.case
        class A(FixtureAdapter):
            def signals(self,f,h,c):
                at=h[-1].end
                x=case.setup if at<=t+300 else replace(case.setup,setup_id="fresh")
                return (bt.Signal(f,x,case.regime),)
        s=self.make(adapter_factory=lambda:A(case,management=False))
        self.feed(s,(rows[0],bar(t,p.entry,p.entry,p.stop,p.stop)))
        r=self.row(s);self.assertEqual(r["trades"],1)
        self.assertEqual(r["recovery_repeats"],1);self.assertIsNone(r["pending_signal"])
        s=self.make(adapter_factory=lambda:A(case,management=False))
        self.feed(s,(bar(t+300,p.entry),))
        r=self.row(s);self.assertEqual(r["recovery_reductions"],1)
        self.assertLess(r["pending_signal"]["risk_factor"],1)
        self.feed(s,(bar(t+600,p.entry,p.target,p.entry,p.target),))
        r=self.row(s);self.assertEqual(r["trades"],2)
        self.assertLess(r["trade_history"][1]["contracts"],r["trade_history"][0]["contracts"])
    def test_foreign_db_config_and_scope(self):
        p=self.root/"shadow-foreign.sqlite"
        with closing(sqlite3.connect(p)) as db,db:db.execute("CREATE TABLE other(x)")
        before=p.read_bytes()
        with self.assertRaises(ValueError):self.make(name="foreign")
        self.assertEqual(p.read_bytes(),before)
        self.make()
        for kw in (dict(account_id="other"),dict(source="different"),dict(mode="forward_observation"),
                   dict(config=replace(self.c,environment="live")),dict(config=replace(self.c,symbol="BTCUSD")),
                   dict(config=replace(self.c,commission_bps=1))):
            with self.assertRaises(ValueError):self.make(**kw)
        with self.assertRaises(ValueError):
            sh.Shadow(self.root/"learning.sqlite",account_id="demo",config=self.c,source="fixture",mode="archive")
    def test_bounded_history_readonly_report_and_missing_evidence(self):
        cf=replace(self.c,history_bars=64)
        s=self.make(cf=cf)
        self.feed(s,tuple(bar(300*(i+1)+30000,100) for i in range(70)))
        r=s.report();self.assertEqual(r["history_bars"],64)
        self.assertEqual(r["observations"],70)
        self.assertEqual(r["execution_effect"],"none");self.assertFalse(r["broker_verified"])
        self.assertTrue(r["warning_counts"])
        before=s.path.read_bytes();s.report();self.assertEqual(s.path.read_bytes(),before)
        for x in r["strategies"]:
            if x["family"]!=self.case.module.FAMILY:
                self.assertEqual(x["status"],"insufficient_evidence");self.assertIsNone(x["net_usd"])
    def test_forward_lag_warning_not_block(self):
        s=self.make(mode="forward_observation")
        _,rows=fixture_bars(self.case)
        r=s.ingest(rows[0],observed_at=rows[0].end+120)
        self.assertEqual(r["status"],"processed")
        self.assertIn("late_observation",{w["code"] for w in r["warnings"]})
        self.assertEqual(s.report()["warning_counts"]["late_observation"],1)
    def test_transaction_rolls_back_on_persistence_failure(self):
        s=self.make();_,rows=fixture_bars(self.case);self.feed(s,rows[:1]);before=s.report()
        with closing(sqlite3.connect(s.path)) as db,db:
            db.execute("CREATE TRIGGER fail_trade BEFORE INSERT ON trades BEGIN SELECT RAISE(ABORT,'fixture'); END")
        with self.assertRaises(sqlite3.DatabaseError):s.ingest(rows[1],observed_at=rows[1].end)
        self.assertEqual(s.report(),before)
        with closing(sqlite3.connect(s.path)) as db,db:db.execute("DROP TRIGGER fail_trade")
        self.feed(s,rows[1:]);self.assertEqual(self.row(s)["trades"],1)
    def test_all_six_native_adaptive_target_next_bar(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side);name=c.module.FAMILY+str(side)
                with self.subTest(name=name):
                    p,rows=fixture_bars(c);t=rows[1].start;mark=c.target_update.mark
                    class A(FixtureAdapter):
                        def manage(self,f,h,a,cfg):
                            if a.bars==1:return Decision("update_stop","fixture_protection",stop=c.protected_stop)
                            if a.bars==2:return c.module.manage(a.position,c.target_update,tick=cfg.tick)
                            return Decision("maintain","fixture")
                    s=self.make(c,name,adapter_factory=lambda:A(c))
                    self.feed(s,(rows[0],bar(t,p.entry,max(p.entry,mark),min(p.entry,mark),mark),bar(t+300,mark)))
                    active=self.row(s,c)["open_position"]
                    self.assertIsNotNone(active)
                    self.assertEqual(len(active["amendments"]),2)
                    self.assertEqual(active["amendments"][-1][1],"target")
                    target=active["position"]["current_target"]
                    self.assertGreater(side*(p.target-target) if c.module.FAMILY=="mark_vwap_mean_reversion" else side*(target-p.target),0)
                    s=self.make(c,name,adapter_factory=lambda:A(c))
                    self.feed(s,(bar(t+600,mark,max(mark,target),min(mark,target),target),))
                    r=self.row(s,c)["trade_history"][0]
                    self.assertEqual((r["exit_reason"],r["closed_at"]),("target",t+900))
                    self.assertEqual(r["final_target"],target)
