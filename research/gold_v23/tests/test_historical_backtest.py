"""M25 synthetic execution tests plus causal adapter checks."""
import unittest, tempfile, sqlite3, json
from pathlib import Path
from contextlib import closing
from dataclasses import replace
from math import sin
from research.gold_v23 import historical_backtest as bt, backtest_features as bf
from research.gold_v23 import trend_pullback as tp, vwap_mean_reversion as vw, opening_range_breakout as orb
from research.gold_v23.contracts import Decision
from test_independent_strategy_matrix import scenarios,directed

def config(**kw):
    return replace(bt.Config("delta_india_demo","XAUTUSD",1000,.02,.2,20,.01,.001,10000,0,0,0,0),**kw)

class FixtureAdapter:
    def __init__(self,case,*,management=True):
        self.c=case;self.management=management;self.seen=[]
    def available(self,f,h):return f==self.c.module.FAMILY
    def signals(self,f,h,c):
        self.seen.append(h[-1].end)
        return (bt.Signal(f,self.c.setup,self.c.regime),) if h[-1].end==self.c.features.boundary else ()
    def manage(self,f,h,a,c):
        if self.management and a.bars==3:
            return self.c.module.manage(a.position,self.c.trail,tick=c.tick)
        return Decision("maintain",self.c.hold_reason)

def bar(t,o,h=None,l=None,c=None):
    return bt.Bar(t,o,o if h is None else h,o if l is None else l,o if c is None else c,100.)

def fixture_bars(case,*,ambiguous=False,gap=False,trail=False):
    p=case.module.plan(case.setup,**dict(tick=.01,contract_units=.001,risk_budget_usd=20,max_contracts=10000,costs_per_unit=0))
    self_side=p.side;e=p.entry;t=case.features.boundary
    rows=[bar(t-300,e)]
    if trail:
        rows.extend([bar(t,e),bar(t+300,e)])
        x=case.trail;ext=getattr(x,"favorable_extreme",x.mark)
        rows.append(bar(t+600,e,max(e,x.mark,ext),min(e,x.mark,ext),x.mark))
        # Future bar touches the newly proposed trailing stop; no same-bar hindsight.
        rows.append(bar(t+900,x.mark,max(x.mark,p.stop),min(x.mark,p.stop),p.stop))
    elif gap:
        rows.extend([bar(t,e),bar(t+300,p.stop-self_side*.5)])
    elif ambiguous:
        rows.append(bar(t,e,max(p.target,p.stop),min(p.target,p.stop),e))
    else:
        rows.append(bar(t,e,max(e,p.target),min(e,p.target),p.target))
    return p,tuple(rows)

class ReplayTests(unittest.TestCase):
    def first(self,case,rows,c=None,adapter=None):
        r=bt.run(rows,adapter or FixtureAdapter(case),c or config())
        return next(x for x in r["strategies"] if x["family"]==case.module.FAMILY)
    def test_all_six_long_short_actual_planner(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side)
                with self.subTest(family=c.module.FAMILY,side=side):
                    p,rows=fixture_bars(c)
                    x=self.first(c,rows)
                    self.assertEqual(x["status"],"simulated")
                    self.assertEqual(x["trades"],1)
                    trade=x["trade_history"][0]
                    self.assertEqual(trade["side"],side)
                    self.assertEqual(trade["opened_at"],rows[0].end)
                    self.assertEqual(trade["exit_reason"],"target")
                    self.assertGreater(trade["net_usd"],0)
                    self.assertEqual(x["regime_results"][c.regime]["trades"],1)
    def test_all_six_real_manager_stop_next_bar(self):
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side)
                with self.subTest(family=c.module.FAMILY,side=side):
                    p,rows=fixture_bars(c,trail=True)
                    x=self.first(c,rows)
                    trade=x["trade_history"][0]
                    self.assertEqual(x["stop_updates"],1)
                    self.assertEqual(trade["amendments"][0][0],rows[-2].end)
                    self.assertEqual(trade["closed_at"],rows[-1].end)
                    self.assertGreater(side*(trade["final_stop"]-trade["initial_stop"]),0)
    def test_ambiguous_stop_first_and_excursion(self):
        c=next(scenarios());p,rows=fixture_bars(c,ambiguous=True)
        x=self.first(c,rows);r=x["trade_history"][0]
        self.assertEqual(r["exit_reason"],"ambiguous_stop_first")
        self.assertLess(r["net_usd"],0)
        self.assertEqual(r["mfe_usd"],0)
        self.assertGreater(x["max_drawdown_usd"],0)
        self.assertEqual(x["profit_factor"],0)
    def test_gap_stop(self):
        c=next(scenarios());p,rows=fixture_bars(c,gap=True)
        r=self.first(c,rows)["trade_history"][0]
        self.assertEqual(r["exit_reason"],"gap_stop")
        self.assertAlmostEqual(r["exit"],p.stop-.5)
    def test_explicit_costs_and_funding(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        cf=config(commission_bps=1.1,half_spread_bps=.25,slippage_bps=.5,funding_bps_per_8h=1)
        r=self.first(c,rows,cf)["trade_history"][0]
        u=r["contracts"]*cf.contract_units
        self.assertAlmostEqual(r["entry"],cf.fill(p.entry,1))
        self.assertAlmostEqual(r["exit"],cf.fill(p.target,-1))
        self.assertAlmostEqual(r["fees_usd"],cf.fee(r["entry"],u)+cf.fee(r["exit"],u))
        self.assertAlmostEqual(r["net_usd"],r["gross_usd"]-r["fees_usd"]-r["funding_usd"])
        self.assertGreater(r["funding_usd"],0)
        self.assertGreater(r["modeled_adverse_execution_usd"],0)
    def test_next_open_gap_reject(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        r=self.first(c,(rows[0],bar(rows[1].start,p.target+1)))
        self.assertEqual(r["fill_rejected"],1)
        self.assertEqual(r["trades"],0)
        self.assertIsNone(r["net_usd"])
    def test_end_of_replay(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        r=self.first(c,(rows[0],bar(rows[1].start,p.entry)))["trade_history"][0]
        self.assertEqual(r["exit_reason"],"end_of_replay")
    def test_pending_close_next_open(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        class Adapter(FixtureAdapter):
            def manage(self,f,h,a,cfg):return Decision("close","native_exit")
        t=rows[1].start
        r=self.first(c,(rows[0],bar(t,p.entry),bar(t+300,p.entry+1)),adapter=Adapter(c))["trade_history"][0]
        self.assertEqual((r["closed_at"],r["exit"],r["exit_reason"]),(t+300,p.entry+1,"native_exit"))
    def test_target_amendment_effective_next_bar(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        class Adapter(FixtureAdapter):
            def manage(self,f,h,a,cfg):return Decision("update_target","nearer",target=p.entry+2)
        t=rows[1].start
        # First management candle already touched the NEW target, not the old.
        r=self.first(c,(rows[0],bar(t,p.entry,p.entry+3,p.entry,p.entry+1),
            bar(t+300,p.entry+1,p.entry+2,p.entry+1,p.entry+2)),adapter=Adapter(c))["trade_history"][0]
        self.assertEqual(r["amendments"][0][0],t+300)
        self.assertEqual(r["closed_at"],t+600)
        self.assertEqual(r["exit"],p.entry+2)
    def test_prefix_future_perturbation(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        t=rows[1].start
        class Adapter(FixtureAdapter):
            def __init__(self,c):super().__init__(c);self.snapshots=[]
            def signals(self,f,h,cfg):
                self.snapshots.append(tuple(h));return super().signals(f,h,cfg)
        a=Adapter(c);b=Adapter(c)
        self.first(c,(rows[0],bar(t,p.entry),bar(t+300,p.entry)),adapter=a)
        self.first(c,(rows[0],bar(t,p.entry),bar(t+300,p.entry+50)),adapter=b)
        self.assertEqual(a.snapshots[0],b.snapshots[0])
        self.assertEqual(len(a.snapshots[0]),1)
    def test_scope_and_invalid_bars(self):
        c=next(scenarios());p,rows=fixture_bars(c)
        for cf in (config(environment="live"),config(symbol="BTCUSD"),config(slippage_bps=-1)):
            with self.assertRaises(ValueError):bt.run(rows,FixtureAdapter(c),cf)
        for bad in ((),(rows[1],rows[0]),(rows[0],rows[0]),(rows[0],replace(rows[1],start=rows[1].start+300)),(replace(rows[0],low=999),)):
            with self.assertRaises(ValueError):bt.run(bad,FixtureAdapter(c),config())
    def test_empty_evidence_not_zero_profit(self):
        c=next(scenarios());_,rows=fixture_bars(c)
        r=bt.run(rows,FixtureAdapter(c),config())
        for x in r["strategies"]:
            if x["family"]!=c.module.FAMILY:
                self.assertEqual(x["status"],"insufficient_evidence")
                self.assertIsNone(x["net_usd"]);self.assertIsNone(x["max_drawdown_usd"])
    def test_archive_readonly_and_window(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"history.sqlite"
            with closing(sqlite3.connect(p)) as db,db:
                db.execute("CREATE TABLE samples(symbol,series,stamp,payload)")
                for t in (300,600):
                    x=dict(time=t,open=100,high=101,low=99,close=100,volume=1)
                    db.execute("INSERT INTO samples VALUES(?,?,?,?)",("XAUTUSD","candle:5m",t,json.dumps(x)))
                    db.execute("INSERT INTO samples VALUES(?,?,?,?)",("BTCUSD","candle:5m",t,json.dumps(x)))
            before=p.read_bytes()
            self.assertEqual(len(bt.load_archive(p,start=300,end=900,as_of=901)),2)
            self.assertEqual(p.read_bytes(),before)
            for kw in (dict(end=1200,as_of=1201),dict(end=900,as_of=899)):
                with self.assertRaises(ValueError):bt.load_archive(p,start=300,**kw)
    def test_native_features_and_partial_groups(self):
        base=86400*100
        bars=tuple(bar(base+i*300,100+i*.02+sin(i/6),101+i*.02+sin(i/6),
            99+i*.02+sin(i/6),100+i*.02+sin(i/6)) for i in range(720))
        a=bf.NativeAdapter()
        self.assertIsNotNone(a.context(bars))
        self.assertEqual(len(bf.grouped(bars[:-1],3600)),59)
        self.assertEqual(len(bf.grouped(bars,3600)),60)
        self.assertTrue(a.available(tp.FAMILY,bars))
        self.assertFalse(a.available(vw.FAMILY,bars))
        self.assertFalse(a.available(orb.FAMILY,bars))
        same=a.context(bars)
        changed=a.context(bars[:-1]+(replace(bars[-1],close=bars[-1].close+.5),))
        self.assertNotEqual(same.ema9,changed.ema9)
    def test_verified_tape_vwap_only(self):
        b=bt.Bar(300,100,103,99,101,5,(vw.TradePrint(301,100,1),vw.TradePrint(302,102,3)))
        self.assertAlmostEqual(bf.vwap_at((b,),300,600).value,101.5)
        self.assertIsNone(bf.vwap_at((replace(b,prints=None),),300,600))
        self.assertIsNone(bf.vwap_at((b,),0,600))
        self.assertFalse(bt.valid_bar(replace(b,prints=(vw.TradePrint(600,101,1),))))
    def test_native_adapter_causal_context(self):
        b0=86400*100
        bars=tuple(bar(b0+i*300,100+i*.02+sin(i/6),101+i*.02+sin(i/6),
            99+i*.02+sin(i/6),100+i*.02+sin(i/6)) for i in range(720))
        a=bf.NativeAdapter()
        x=a.context(bars[:-1]);a.context(bars)
        self.assertEqual(x,a.context(bars[:-1]))
        self.assertEqual(a.signals(tp.FAMILY,bars[:-1],config()),bf.NativeAdapter().signals(tp.FAMILY,bars[:-1],config()))

    def test_native_target_proposals_across_all_families(self):
        from research.gold_v23.contracts import Position
        for case in scenarios():
            for side in (1,-1):
                c=directed(case,side)
                with self.subTest(family=c.module.FAMILY,side=side):
                    p=c.module.plan(c.setup,**dict(tick=.01,contract_units=.001,
                        risk_budget_usd=20,max_contracts=10000,costs_per_unit=c.cost))
                    pos=Position(p,p.entry,c.protected_stop,p.target)
                    m=c.target_update
                    decision=c.module.manage(pos,m,tick=.01)
                    self.assertEqual(decision.action,"update_target")
                    a=bt.Active(pos,bt.Signal(p.family,c.setup,c.regime),c.features.boundary,
                        c.features.boundary,0.,p.entry)
                    t=c.features.boundary+900
                    b=bar(t,m.mark)
                    bt.amend(a,decision,b,config())
                    self.assertEqual(a.position.current_target,decision.target)
                    self.assertEqual(a.amendments[0][0],b.end)
                    self.assertEqual(a.position.current_stop,pos.current_stop)
                    if side*(decision.target-p.target)>0:
                        z=bar(b.end,m.mark,max(m.mark,p.target),min(m.mark,p.target),p.target)
                        self.assertIsNone(bt.bracket(a,z))
                    z=bar(b.end,m.mark,max(m.mark,decision.target),min(m.mark,decision.target),decision.target)
                    self.assertEqual(bt.bracket(a,z)[1],"target")
    def test_native_verified_tape_context_for_vwap_and_orb(self):
        from datetime import date
        w=orb.session("london",date(2026,12,14))
        end=w.range_end+600
        start=end-720*300
        rows=[]
        for i in range(720):
            t=start+i*300;v=100+i*.02+sin(i/6)
            rows.append(bt.Bar(t,v,v+1,v-1,v,2,(vw.TradePrint(t+10,v-.1,1),vw.TradePrint(t+20,v+.1,1))))
        h=tuple(rows);a=bf.NativeAdapter()
        self.assertTrue(a.available(vw.FAMILY,h))
        self.assertTrue(a.available(orb.FAMILY,h))
        for family in (vw.FAMILY,orb.FAMILY):
            signals=a.signals(family,h,config())
            self.assertTrue(signals)
            self.assertTrue(all(x.family==family for x in signals))
        broken=h[:-2]+(replace(h[-2],prints=None),h[-1])
        self.assertFalse(a.available(vw.FAMILY,broken))
        self.assertFalse(a.available(orb.FAMILY,broken))
