"""M26 causal fold and evidence diagnostics regression tests."""
import unittest
from dataclasses import replace
from research.gold_v23 import historical_backtest as bt, walk_forward as wf
from research.gold_v23.contracts import Decision
from test_historical_backtest import config,bar
from test_independent_strategy_matrix import scenarios

class Adapter:
    def __init__(self,case,log):
        self.case=case;self.log=log
    def available(self,f,h):
        return f==self.case.module.FAMILY
    def signals(self,f,h,c):
        self.log.append((h[0].start,h[-1].end,tuple(x.close for x in h)))
        return (bt.Signal(f,self.case.setup,self.case.regime),)
    def manage(self,f,h,a,c):return Decision("maintain","fixture")

class WalkForwardTests(unittest.TestCase):
    def setUp(self):
        self.case=next(scenarios())
        self.c=config(history_bars=64,commission_bps=1.1,half_spread_bps=.25,slippage_bps=.5,funding_bps_per_8h=1)
        self.p=wf.Policy(64,8,6,3,6,4,2,2.)
        self.bars=tuple(bar(300*(i+1),100,110,99,100) for i in range(87))
        self.logs=[]
    def run_wf(self,bars=None,**kw):
        def factory():
            log=[];self.logs.append(log);return Adapter(self.case,log)
        return wf.run(self.bars if bars is None else bars,self.c,self.p,adapter_factory=factory,**kw)
    def test_windows_nonoverlap_and_training_precedes(self):
        w=wf.folds(self.bars,self.p)
        self.assertEqual(len(w),2)
        self.assertEqual(w[0].train_start,self.bars[64].start)
        self.assertEqual(w[0].evaluation_start,self.bars[72].start)
        self.assertEqual(w[0].train_end,w[0].evaluation_start)
        self.assertEqual(w[0].evaluation_end,w[1].evaluation_start)
        self.assertEqual(w[1].warmup_start,self.bars[6].start)
    def test_insufficient_history(self):
        r=self.run_wf(self.bars[:77])
        self.assertEqual(r["status"],"insufficient_history")
        self.assertEqual(r["required_bars"],78)
        self.assertEqual(r["strategies"],[])
        self.assertFalse(self.logs)
    def test_warmup_no_trades_or_signals(self):
        log=[]
        start=self.bars[64].start
        r=bt.run(self.bars[:72],Adapter(self.case,log),self.c,trade_start=start)
        self.assertEqual((r["start"],r["warmup_bars"],r["bars"]),(start,64,8))
        self.assertTrue(log)
        self.assertTrue(all(x[1]>start for x in log))
        trades=r["strategies"][0]["trade_history"]
        self.assertTrue(trades)
        self.assertTrue(all(start<t["signal_at"]<=t["opened_at"]<=t["closed_at"]<=r["end"] for t in trades))
    def test_invalid_warmup_boundary(self):
        for t in (0,301,self.bars[-1].end,True):
            with self.assertRaises(ValueError):bt.run(self.bars,Adapter(self.case,[]),self.c,trade_start=t)
    def test_fold_aggregation_and_tail(self):
        r=self.run_wf()
        self.assertEqual((r["fold_count"],r["evaluation_bars"],r["unused_tail_bars"]),(2,12,3))
        x=r["strategies"][0]["evaluation"]
        folds=[v["strategies"][0]["evaluation"] for v in r["folds"]]
        self.assertGreater(x["trades"],0)
        self.assertEqual(x["trades"],sum(f["trades"] for f in folds))
        self.assertAlmostEqual(x["net_usd"],sum(f["net_usd"] for f in folds))
        self.assertEqual(x["worst_fold_drawdown_usd"],max(f["max_drawdown_usd"] for f in folds))
        self.assertEqual(sum(v["trades"] for v in x["regime_results"].values()),x["trades"])
        self.assertEqual(r["capital_model"],"reset_each_window")
        self.assertEqual(r["training_method"],"fixed_policy_reference_no_fitting")
        self.assertFalse(r["untouched_holdout_established"])
        self.assertTrue(r["previously_examined"])
        self.assertEqual(r["execution_effect"],"none")
    def test_missing_family_not_zero_performance(self):
        r=self.run_wf()
        for x in r["strategies"][1:]:
            y=x["evaluation"]
            self.assertEqual(y["status"],"insufficient_evidence")
            self.assertIsNone(y["net_usd"])
            self.assertIsNone(y["worst_fold_drawdown_usd"])
            self.assertEqual(y["missing_evidence_folds"],2)
            self.assertFalse(x["robustness_established"])
    def test_training_invariant_to_own_evaluation_prices(self):
        a=self.run_wf()
        changed=tuple(replace(x,open=120,high=125,low=119,close=120) if i>=72 else x for i,x in enumerate(self.bars))
        b=self.run_wf(changed)
        self.assertEqual(a["folds"][0]["strategies"][0]["train"],b["folds"][0]["strategies"][0]["train"])
        self.assertNotEqual(a["folds"][0]["strategies"][0]["evaluation"],b["folds"][0]["strategies"][0]["evaluation"])
    def test_earlier_fold_invariant_to_later_bars(self):
        a=self.run_wf()
        changed=tuple(replace(x,open=120,high=125,low=119,close=120) if i>=78 else x for i,x in enumerate(self.bars))
        b=self.run_wf(changed)
        self.assertEqual(a["folds"][0],b["folds"][0])
    def test_adapter_receives_no_future_and_resets(self):
        r=self.run_wf()
        self.assertEqual(len(self.logs),6)
        for i,fold in enumerate(r["folds"]):
            w=fold["window"]
            for j,(start,end) in enumerate(((w["train_start"],w["train_end"]),(w["evaluation_start"],w["evaluation_end"]),(w["evaluation_start"],w["evaluation_end"]))):
                for first,last,prices in self.logs[3*i+j]:
                    self.assertTrue(start<last<end)
                    self.assertLessEqual(len(prices),64)
                    self.assertGreaterEqual(first,start-64*300)
    def test_stress_fixed_costs_and_sample_flags(self):
        r=self.run_wf()
        for key in ("commission_bps","half_spread_bps","slippage_bps","funding_bps_per_8h"):
            self.assertEqual(r["stress_config"][key],2*r["config"][key])
        self.assertTrue(all(not x["robustness_established"] for x in r["strategies"]))
        r2=wf.run(self.bars,self.c,replace(self.p,min_evaluation_trades=100),adapter_factory=lambda:Adapter(self.case,[]))
        self.assertEqual(r2["strategies"][0]["evaluation"]["status"],"insufficient_sample")
    def test_diagnostics_not_overfitting_proof(self):
        train=dict(trades=3,net_usd=12,evidence_bars=100)
        test=dict(trades=2,net_usd=-2,evidence_bars=50)
        stress=dict(trades=0,net_usd=None,evidence_bars=50)
        x=wf.compare(train,test,stress,self.p)
        self.assertIn("positive_train_to_nonpositive_evaluation",x["diagnostics"])
        self.assertIn("evaluation_expectancy_below_half_training",x["diagnostics"])
        self.assertIn("no_stress_trades",x["diagnostics"])
        self.assertFalse(x["overfitting_proven"])
    def test_config_validation(self):
        for p in (replace(self.p,warmup_bars=63),replace(self.p,evaluation_bars=1),replace(self.p,stress_multiplier=1),replace(self.p,min_regime_trades=True)):
            with self.assertRaises(ValueError):wf.run(self.bars,self.c,p)
        with self.assertRaises(ValueError):wf.run(self.bars,replace(self.c,environment="live"),self.p)
        with self.assertRaises(ValueError):wf.run(self.bars,replace(self.c,symbol="BTCUSD"),self.p)
        with self.assertRaises(ValueError):wf.run(self.bars[:73]+self.bars[74:],self.c,self.p)
