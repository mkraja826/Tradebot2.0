import unittest
from strategy_analytics import report,FAMILIES

A=FAMILIES[0]
BASE=dict(account="fixture",symbol="XAUTUSD",environment="demo",mode="executed")


class MetricTests(unittest.TestCase):
    def calculate(self,values,mode="executed"):
        episodes=[];events=[]
        for n,(gross,fee,funding) in enumerate(values):
            eid=str(n)
            episodes.append(dict(BASE,episode_id=eid,strategy_id=A,state="closed",closed_at=n+1,complete=True))
            for kind,amount in [("realized_pnl",gross),("fee",fee),("funding",funding)]:
                events.append(dict(BASE,event_id=eid+kind,episode_id=eid,kind=kind,amount=amount,currency="USD"))
        return report(episodes,events,account="fixture",start=0,end=100,mode=mode)

    def test_gross_costs_factor_expectancy_and_chronological_drawdown(self):
        m=self.calculate([("10","-1","1"),("-4","-1","0"),("-2","-1","0"),("3","0","0")])["strategies"][A]
        self.assertEqual((m["gross_pnl"],m["fees"],m["funding"],m["verified_net_pnl"]),("7","-3","1","5"))
        self.assertEqual((m["profit_factor"],m["expectancy"],m["maximum_drawdown"]),("1.625","1.25","8"))
        self.assertEqual((m["wins"],m["losses"],m["win_rate"]),(2,2,"0.5"))

    def test_no_loss_is_not_infinite_or_fabricated(self):
        m=self.calculate([("1","0","0")])["strategies"][A]
        self.assertIsNone(m["profit_factor"]);self.assertEqual(m["profit_factor_status"],"no_losses")

    def test_no_trades_and_shadow_do_not_inherit_executed_performance(self):
        r=self.calculate([("100","-1","0")],mode="shadow")
        self.assertEqual(r["mode"],"shadow")
        for key in ["gross_pnl","verified_net_pnl","expectancy","maximum_drawdown","fees","funding"]:
            self.assertIsNone(r["strategies"][A][key])

    def test_all_losses_drawdown_begins_at_zero(self):
        m=self.calculate([("-2","0","0"),("-3","0","0")])["strategies"][A]
        self.assertEqual(m["maximum_drawdown"],"5");self.assertEqual(m["profit_factor"],"0")


if __name__=="__main__":unittest.main()
