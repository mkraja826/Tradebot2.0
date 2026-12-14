import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from research.gold_v23 import strategy_memory as sm, profit_retention as pr, loss_recovery as lr
from research.gold_v23 import arbitration as a, trend_pullback as tp, swing_continuation as sw
from research.gold_v23.market_features import Features, Economics

class StrategyMemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"learning.sqlite"
        self.kw=dict(account_id="demo-research-1",environment="delta_india_demo",symbol="XAUTUSD")
        self.f=Features(600,605,100,99,2,99.9,100,prior_atr=2,ema9=99,ema21=98,
                        hourly_ema20=105,hourly_ema50=95,mid_direction=1,
                        adx5=30,adx15=30,macd=.5,prior_macd=.2)
        self.e=Economics(.01,.001,10,10000,.2,.1,0)
        self.t=tp.PullbackSetup(1,100,2,105,95,1,30,99,98,99,99,98,100,96,110,"old")
        self.s=sw.SwingSetup(1,100,2,99,98,30,.2,.5,99,100,98,95,99.5,97,108,7)
    def ledger(self,**kw):
        return sm.Ledger(self.path,**dict(self.kw,**kw))
    def episode(self,trade_id="t1",*,f=None,setup=None,family=None,exit_price=102,
                peak=104,reason="tp",closed=700,quotes=True):
        f=f or self.f
        setup=setup or self.t
        family=family or tp.FAMILY
        c=a.Candidate(family,f.boundary,setup)
        result=a.arbitrate(f,self.e,[c])
        self.assertIsNotNone(result.selected)
        p=result.selected.plan
        ep=pr.open_episode(trade_id,p,fill=p.entry,contract_units=self.e.contract_units,
            opened_at=f.as_of,entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
        if quotes:
            ep=pr.observe(ep,pr.Quote(f.as_of+1,98,98.1,.2))
            ep=pr.observe(ep,pr.Quote(f.as_of+2,peak,peak+.1,.2))
        ep=pr.close_episode(ep,pr.ExitFill(closed,exit_price,.3,.1,reason))
        return ep,c,f
    def test_record_and_summary(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            self.assertEqual(db.record(ep,c,f),"recorded")
            s=db.summaries(as_of=700)[0]
            self.assertEqual((s.family,s.version,s.regime),(tp.FAMILY,tp.VERSION,"trend"))
            self.assertEqual((s.trades,s.wins,s.losses),(1,1,0))
            self.assertAlmostEqual(s.net_usd,ep.realized_net_usd)
            self.assertAlmostEqual(s.fees_usd,.5)
            self.assertAlmostEqual(s.funding_usd,.1)
            self.assertAlmostEqual(s.mean_mfe_usd,ep.mfe_usd)
            self.assertAlmostEqual(s.mean_mae_usd,ep.mae_usd)
            self.assertAlmostEqual(s.mean_net_r,ep.realized_net_usd/ep.initial_risk_usd)
            self.assertAlmostEqual(s.capture_fraction,ep.realized_net_usd/ep.peak_net_usd)
            self.assertIsNone(s.profit_factor)
            self.assertTrue(db.integrity_ok())
    def test_restart_memory(self):
        ep,c,f=self.episode(exit_price=99,reason="sl",peak=104)
        expected=lr.review(ep,c,environment="delta_india_demo",symbol="XAUTUSD")
        with self.ledger() as db:
            db.record(ep,c,f)
        with self.ledger() as db:
            m=db.recover_memory(as_of=700)
            self.assertEqual(m.reviews,(expected,))
            self.assertEqual(lr.assess(m,c,as_of=700).status,"failed_setup_repeat")
            self.assertEqual(lr.assess(m,c,as_of=700).risk_factor,.85)
    def test_idempotent_after_restart(self):
        args=self.episode()
        with self.ledger() as db:
            db.record(*args)
        with self.ledger() as db:
            self.assertEqual(db.record(*args),"already_recorded")
            self.assertEqual(db.summaries(as_of=700)[0].trades,1)
    def test_conflict_no_overwrite(self):
        with self.ledger() as db:
            db.record(*self.episode())
            before=db.summaries(as_of=700)
            with self.assertRaisesRegex(ValueError,"conflicting_trade_id"):
                db.record(*self.episode(exit_price=99))
            self.assertEqual(db.summaries(as_of=700),before)
    def test_regime_and_family_groups(self):
        f2=replace(self.f,adx15=22)
        t2=replace(self.t,adx15=22,setup_id="new")
        with self.ledger() as db:
            db.record(*self.episode("a"))
            db.record(*self.episode("b",f=f2,setup=t2,exit_price=99,reason="sl"))
            db.record(*self.episode("c",setup=self.s,family=sw.FAMILY))
            groups=db.summaries(as_of=700)
            self.assertEqual({(x.family,x.regime) for x in groups},
                {(tp.FAMILY,"trend"),(tp.FAMILY,"mixed"),(sw.FAMILY,"trend")})
            self.assertEqual(len(db.summaries(as_of=700,family=tp.FAMILY)),2)
            self.assertEqual(len(db.summaries(as_of=700,regime="mixed")),1)
            total=db.summaries(as_of=700,family=tp.FAMILY,by_regime=False)[0]
            self.assertEqual((total.regime,total.trades,total.wins,total.losses),("all",2,1,1))
            self.assertEqual(len(db.recover_memory(as_of=700,family=sw.FAMILY).reviews),1)
    def test_no_future_leakage(self):
        with self.ledger() as db:
            db.record(*self.episode("early",closed=700))
            db.record(*self.episode("late",closed=800))
            self.assertEqual(db.summaries(as_of=699),())
            self.assertEqual(db.summaries(as_of=700)[0].trades,1)
            self.assertEqual(len(db.recover_memory(as_of=700).reviews),1)
    def test_loss_classification_and_capture(self):
        a1=self.episode("a",exit_price=102)
        a2=self.episode("b",exit_price=99,reason="sl")
        with self.ledger() as db:
            db.record(*a1)
            db.record(*a2)
            s=db.summaries(as_of=700)[0]
            net=a1[0].realized_net_usd+a2[0].realized_net_usd
            self.assertEqual(s.loss_counts,(("positive_peak_giveback",1),))
            self.assertAlmostEqual(s.net_usd,net)
            self.assertAlmostEqual(s.capture_fraction,net/(a1[0].peak_net_usd+a2[0].peak_net_usd))
            self.assertAlmostEqual(s.profit_factor,a1[0].realized_net_usd/-a2[0].realized_net_usd)
    def test_missing_quote_coverage(self):
        with self.ledger() as db:
            db.record(*self.episode(exit_price=99,reason="sl",quotes=False))
            s=db.summaries(as_of=700)[0]
            self.assertEqual(s.trades_with_quotes,0)
            self.assertIsNone(s.capture_fraction)
            self.assertEqual(s.loss_counts,(("protective_stop_loss",1),))
    def test_scope_mismatch(self):
        with self.ledger() as db:
            db.record(*self.episode())
        for kw in (dict(account_id="different"),dict(environment="live"),dict(symbol="BTCUSD")):
            with self.assertRaises(ValueError):
                self.ledger(**kw)
        with self.ledger() as db:
            self.assertEqual(db.summaries(as_of=700)[0].trades,1)
    def test_foreign_database_unchanged(self):
        con=sqlite3.connect(self.path)
        con.execute("CREATE TABLE unrelated(x)")
        con.execute("INSERT INTO unrelated VALUES(1)")
        con.commit()
        con.close()
        before=self.path.read_bytes()
        with self.assertRaisesRegex(ValueError,"foreign_or_unsupported_database"):
            self.ledger()
        self.assertEqual(self.path.read_bytes(),before)
    def test_unsupported_version(self):
        with self.ledger() as db:
            db.db.execute("PRAGMA user_version=999")
        with self.assertRaises(ValueError):
            self.ledger()
    def test_symlink_path(self):
        p=Path(self.tmp.name)/"elsewhere"
        p.touch()
        self.path.symlink_to(p)
        with self.assertRaises(ValueError):
            self.ledger()
    def test_entry_snapshot_validation(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            for cc,ff in ((replace(c,boundary=300),f),(c,replace(f,as_of=606)),
                          (replace(c,setup=object()),f),(c,replace(f,close=101))):
                with self.assertRaises(ValueError):
                    db.record(ep,cc,ff)
            self.assertEqual(db.summaries(as_of=700),())
    def test_open_episode_rejected(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            with self.assertRaises(ValueError):
                db.record(replace(ep,closed=False),c,f)
    def test_corrupt_metrics_rejected(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            for bad in (replace(ep,mfe_usd=-1),replace(ep,peak_net_usd=-100),
                        replace(ep,realized_net_usd=999)):
                with self.assertRaises(ValueError):
                    db.record(bad,c,f)
    def test_crash_rollback(self):
        with self.ledger() as db:
            db.record(*self.episode())
        # Kill a separate test process after an uncommitted update.
        script="import sqlite3,sys,os; c=sqlite3.connect(sys.argv[1]); c.execute('BEGIN IMMEDIATE'); c.execute('UPDATE learning SET net=999'); os._exit(17)"
        result=subprocess.run([sys.executable,"-c",script,str(self.path)],check=False)
        self.assertEqual(result.returncode,17)
        with self.ledger() as db:
            self.assertTrue(db.integrity_ok())
            self.assertAlmostEqual(db.summaries(as_of=700)[0].net_usd,self.episode()[0].realized_net_usd)
    def test_concurrent_connections_idempotence(self):
        args=self.episode()
        with self.ledger() as a1,self.ledger() as a2:
            self.assertEqual(a1.record(*args),"recorded")
            self.assertEqual(a2.record(*args),"already_recorded")
            self.assertEqual(a2.summaries(as_of=700)[0].trades,1)
    def test_bad_query_args(self):
        with self.ledger() as db:
            for kw in (dict(as_of=-1),dict(as_of=700,family="unknown"),
                       dict(as_of=700,regime="unknown"),dict(as_of=700,by_regime=1)):
                with self.assertRaises(ValueError):
                    db.summaries(**kw)
    def test_compact_storage(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            for i in range(1000):
                db.record(replace(ep,trade_id=f"trade-{i}"),c,f)
            self.assertEqual(db.summaries(as_of=700)[0].trades,1000)
            self.assertTrue(db.integrity_ok())
        size=self.path.stat().st_size
        print(f"COMPACT_LEDGER_1000_ROWS_BYTES={size}")
        self.assertLess(size,1024*1024)

    def test_compact_trade_record(self):
        ep,c,f=self.episode()
        with self.ledger() as db:
            db.record(ep,c,f)
            self.assertIsNone(db.trade_record("t1",as_of=699))
            x=db.trade_record("t1",as_of=700)
            self.assertEqual(x["setup_identity"],"old")
            self.assertEqual(x["contracts"],ep.plan.contracts)
            self.assertEqual(x["entry_fill"],ep.fill)
            self.assertEqual(x["exit_fill"],ep.last_exit_price)
            self.assertEqual(x["initial_stop"],ep.plan.stop)
            self.assertEqual(x["initial_target"],ep.plan.target)
            self.assertIsNone(db.trade_record("unknown",as_of=700))
    def test_all_six_real_planners(self):
        from datetime import date
        from research.gold_v23 import structure_breakout as sb, volatility_expansion as ve
        from research.gold_v23 import vwap_mean_reversion as vw, opening_range_breakout as orb
        sf=replace(self.f,close=101,prior_close=99.5,ask=101,bid=100.9,prior_atr=1.5)
        sx=sb.BreakoutSetup(1,101,94,100,2,1.5,99.5,sb.Bar(99.8,101.1,99.7,101,600),7)
        ef=Features(600,605,100.4,99,2.5,100.35,100.4,prior_atr=1.8,
                    bandwidth=1.5,prior_bandwidth=1,compression_percentile=20)
        ex=ve.ExpansionSetup(1,100.4,97,100,1.8,2.5,1,1.5,20,4,99,97.7,100.5,97.6,100.4,.8,.05,7)
        vf=Features(600,605,103,102,2,102.95,103,prior_atr=2,adx5=18,vwap=110,prior_vwap=110)
        vx=vw.ReversionSetup(1,103,vw.Vwap(0,300,110,5,100),vw.Vwap(0,600,110,5,120),
                             2,2,18,29,36,100,103,102,102,103.2,101.9,103,.05,7)
        w=orb.session("london",date(2026,12,14))
        t=w.range_end
        of=Features(t+600,t+605,101.1,101,2,100.95,101,vwap=100,sessions=(w,))
        ox=orb.OrbSetup(1,101,orb.OpeningRange(w,96,100),orb.Bar(t,98,99.8,97.5,99.5),
             orb.Bar(t+300,99.6,101.1,99.5,101),orb.Bar(t+600,100.9,101.4,100.6,101.1),
             of.as_of,2,100,.8,.05,7)
        examples=[(tp.FAMILY,self.t,self.f,self.e),(sw.FAMILY,self.s,self.f,self.e),
            (sb.FAMILY,sx,sf,self.e),(ve.FAMILY,ex,ef,replace(self.e,commission=.05,adverse_execution=.05)),
            (vw.FAMILY,vx,vf,self.e),(orb.FAMILY,ox,of,self.e)]
        with self.ledger() as db:
            for family,x,f,e in examples:
                c=a.Candidate(family,f.boundary,x)
                p=a.arbitrate(f,e,[c]).selected.plan
                ep=pr.open_episode(family,p,fill=p.entry,contract_units=e.contract_units,
                     opened_at=f.as_of,entry_fee_usd=.2,environment="delta_india_demo",symbol="XAUTUSD")
                ep=pr.close_episode(ep,pr.ExitFill(f.as_of+1,p.entry-.5,.2,0,"sl"))
                db.record(ep,c,f)
        with self.ledger() as db:
            rows=db.recover_memory(as_of=of.as_of+1).reviews
            self.assertEqual({r.setup.family for r in rows},set(a.FAMILIES))
            self.assertEqual(len(db.summaries(as_of=of.as_of+1)),6)
            self.assertEqual(db.trade_record(orb.FAMILY,as_of=of.as_of+1)["opening_sessions"],("london",))
            self.assertEqual(db.trade_record(sw.FAMILY,as_of=of.as_of+1)["setup_identity"],7)
