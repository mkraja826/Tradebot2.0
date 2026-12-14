import unittest
from dataclasses import replace
from research.gold_v23 import profit_retention as r
from research.gold_v23.contracts import EntryPlan, Position, Decision
from research.gold_v23.arbitration import FAMILIES

class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.family=FAMILIES[0]
        self.p=EntryPlan(self.family,r.OWNERS[self.family],1,100,95,120,2,1000,5.4,19.6,.4)
        self.pos=Position(self.p,100,95,120)
        self.hold=Decision("maintain","no_new_pullback_management_action")
    def start(self,plan=None,**kw):
        args=dict(fill=100,contract_units=.001,opened_at=100,entry_fee_usd=.2,
                  environment="delta_india_demo",symbol="XAUTUSD")
        args.update(kw)
        return r.open_episode("trade-1",plan or self.p,**args)
    def sample(self,ep=None):
        ep=ep or self.start()
        ep=r.observe(ep,r.Quote(101,98,98.1,.2))
        ep=r.observe(ep,r.Quote(102,112,112.1,.2))
        return r.observe(ep,r.Quote(103,110,110.1,.2))
    def suggest(self,ep=None,pos=None,**kw):
        args=dict(timestamp=103,mark=110.05,tick=.01,minimum_gap=.1,strategy_decision=self.hold)
        args.update(kw)
        return r.protection(ep or self.sample(),pos or self.pos,**args)
    def test_excursions(self):
        m=r.metrics(self.sample())
        self.assertEqual((m.mfe_usd,m.mae_usd,m.samples),(12,2,3))
        self.assertAlmostEqual(m.peak_net_usd,11.6)
        self.assertAlmostEqual(m.net_usd,9.6)
        self.assertAlmostEqual(m.giveback_usd,2)
        self.assertAlmostEqual(m.capture_fraction,9.6/11.6)
    def test_long_uses_bid(self):
        m=r.metrics(r.observe(self.start(),r.Quote(101,99,101,.2)))
        self.assertEqual(m.mae_usd,1)
        self.assertEqual(m.mfe_usd,0)
    def test_short_uses_ask(self):
        p=replace(self.p,side=-1,stop=105,target=80)
        ep=self.start(p)
        ep=r.observe(ep,r.Quote(101,87,88,.2))
        ep=r.observe(ep,r.Quote(102,101,102,.2))
        self.assertEqual((ep.mfe_usd,ep.mae_usd),(12,2))
        self.assertAlmostEqual(ep.current_net_usd,-2.4)
    def test_actual_exit_fees(self):
        ep=r.close_episode(self.sample(),r.ExitFill(104,109,.3,.1,"tp"))
        m=r.metrics(ep)
        self.assertTrue(m.closed)
        self.assertAlmostEqual(m.net_usd,8.4)
        self.assertAlmostEqual(m.giveback_usd,3.2)
        self.assertAlmostEqual(m.net_r,8.4/5.4)
        self.assertEqual(m.exit_reason,"tp")
    def test_exit_extends_observed_peak(self):
        ep=r.close_episode(self.sample(),r.ExitFill(104,115,.2,0,"tp"))
        self.assertEqual(ep.mfe_usd,15)
        self.assertEqual(r.metrics(ep).capture_fraction,1)
    def test_loss_after_profit(self):
        ep=r.close_episode(self.sample(),r.ExitFill(104,99,.2,0,"sl"))
        m=r.metrics(ep)
        self.assertLess(m.capture_fraction,0)
        self.assertGreater(m.giveback_fraction,1)
    def test_no_positive_peak(self):
        ep=r.observe(self.start(),r.Quote(101,99,99.1,.2))
        ep=r.close_episode(ep,r.ExitFill(102,98,.2,0,"sl"))
        self.assertIsNone(r.metrics(ep).capture_fraction)
        self.assertIsNone(r.metrics(ep).giveback_fraction)
    def test_no_observations(self):
        m=r.metrics(self.start())
        self.assertIsNone(m.net_usd)
        self.assertIsNone(m.peak_net_usd)
        self.assertIsNone(m.capture_fraction)
    def test_funding_signed(self):
        ep=r.observe(self.start(),r.Quote(101,101,101.1,.2,-.1))
        self.assertAlmostEqual(ep.current_net_usd,.7)
    def test_fill_relative_risk(self):
        ep=self.start(fill=101,entry_fee_usd=.5)
        self.assertAlmostEqual(ep.initial_risk_usd,6.5)
    def test_demo_only(self):
        for kw in (dict(environment="live"),dict(symbol="BTCUSD"),dict(fill=94),dict(entry_fee_usd=-1)):
            with self.assertRaises(ValueError):
                self.start(**kw)
    def test_bad_owner(self):
        with self.assertRaises(ValueError):
            self.start(replace(self.p,version="old"))
    def test_bad_quotes(self):
        ep=self.sample()
        for q in (r.Quote(103,110,110.1,.2),r.Quote(104,111,110,.2),
                  r.Quote(104,110,110.1,-1),r.Quote(104,float("nan"),111,.2)):
            with self.assertRaises(ValueError):
                r.observe(ep,q)
    def test_closed_is_final(self):
        ep=r.close_episode(self.sample(),r.ExitFill(104,109,.2,0,"sl"))
        with self.assertRaises(ValueError):
            r.observe(ep,r.Quote(105,110,111,.2))
        with self.assertRaises(ValueError):
            r.close_episode(ep,r.ExitFill(105,109,.2,0,"sl"))
    def test_exit_validation(self):
        for x in (r.ExitFill(102,109,.2,0,"sl"),r.ExitFill(104,109,-1,0,"sl"),
                  r.ExitFill(104,109,.2,0,"")):
            with self.assertRaises(ValueError):
                r.close_episode(self.sample(),x)
    def test_protection(self):
        x=self.suggest()
        self.assertEqual(x.status,"proposed")
        self.assertAlmostEqual(x.suggested_stop,105.04)
        self.assertGreaterEqual(x.estimated_locked_net_usd,11.6*.4-1e-8)
        self.assertEqual(x.execution_effect,"none")
    def test_short_protection(self):
        p=replace(self.p,side=-1,stop=105,target=80)
        ep=self.start(p)
        ep=r.observe(ep,r.Quote(101,87.9,88,.2))
        ep=r.observe(ep,r.Quote(103,89.9,90,.2))
        x=self.suggest(ep,Position(p,100,105,80),mark=89.95)
        self.assertEqual(x.status,"proposed")
        self.assertAlmostEqual(x.suggested_stop,94.96)
    def test_no_loosen(self):
        self.assertEqual(self.suggest(pos=replace(self.pos,current_stop=106)).status,"no_feasible_tightening")
    def test_no_cross(self):
        self.assertEqual(self.suggest(minimum_gap=6).status,"no_feasible_tightening")
    def test_origin_priority(self):
        for d in (Decision("close","exit"),Decision("update_target","extend",target=125),
                  Decision("update_stop","trail",stop=105),Decision("maintain","invalid_or_incomplete_evidence")):
            self.assertEqual(self.suggest(strategy_decision=d).status,"originating_strategy_priority")
    def test_stale(self):
        self.assertEqual(self.suggest(timestamp=104).status,"missing_or_stale_evidence")
    def test_owner_mismatch(self):
        self.assertEqual(self.suggest(pos=replace(self.pos,fill=101)).status,"ownership_or_episode_mismatch")
    def test_giveback_adjustment(self):
        ep=r.observe(self.sample(),r.Quote(104,104,104.1,.2))
        x=self.suggest(ep,timestamp=104,mark=104.05)
        self.assertEqual(x.status,"proposed")
        self.assertAlmostEqual(x.suggested_stop,102.2)
    def test_insufficient_profit(self):
        ep=r.observe(self.start(),r.Quote(101,101,101.1,.2))
        ep=r.observe(ep,r.Quote(103,102,102.1,.2))
        self.assertEqual(self.suggest(ep,mark=102.05).status,"insufficient_net_profit")
    def test_six_strategy_ownership(self):
        reasons=("no_new_pullback_management_action","no_new_swing_management_action",
                 "no_new_breakout_management_action","no_new_expansion_management_action",
                 "no_new_reversion_management_action","no_new_opening_range_action")
        self.assertEqual(set(r.POLICIES),set(FAMILIES))
        stops=[]
        for family,reason in zip(FAMILIES,reasons):
            p=replace(self.p,family=family,version=r.OWNERS[family])
            ep=self.sample(self.start(p))
            x=self.suggest(ep,Position(p,100,95,120),strategy_decision=Decision("maintain",reason))
            self.assertEqual(x.status,"proposed")
            stops.append(x.suggested_stop)
        self.assertGreater(len(set(stops)),3)
    def test_summary(self):
        a=r.close_episode(self.sample(),r.ExitFill(104,109,.2,0,"tp"))
        b=r.close_episode(replace(self.sample(),trade_id="trade-2"),r.ExitFill(104,99,.2,0,"sl"))
        other=FAMILIES[1]
        c=self.start(replace(self.p,family=other,version=r.OWNERS[other]))
        c=r.close_episode(replace(c,trade_id="trade-3"),r.ExitFill(104,101,.2,0,"tp"))
        d=replace(self.start(),trade_id="open")
        groups={x.family:x for x in r.summarize([a,b,c,d])}
        self.assertEqual(groups[self.family].trades,2)
        self.assertEqual(groups[self.family].wins,1)
        self.assertAlmostEqual(groups[self.family].net_usd,7.2)
        self.assertAlmostEqual(groups[self.family].capture_fraction,7.2/23.2)
        self.assertEqual(groups[other].trades_with_quotes,0)
    def test_duplicate_summary(self):
        ep=self.sample()
        with self.assertRaises(ValueError):
            r.summarize([ep,ep])
    def test_exit_only_sample(self):
        ep=r.close_episode(self.start(),r.ExitFill(101,101,.2,0,"tp"))
        self.assertEqual(ep.samples,0)
        self.assertEqual(r.metrics(ep).mfe_usd,1)

