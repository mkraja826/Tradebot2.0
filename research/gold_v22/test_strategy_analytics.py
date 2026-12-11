import unittest
from strategy_analytics import report, FAMILIES

SCOPE = dict(account="fixture", symbol="XAUTUSD", environment="demo", mode="executed")
A, B = FAMILIES[:2]


def episode(eid="e1", family=A, **kw):
    return {**SCOPE, "episode_id":eid, "strategy_id":family,
            "state":"closed", "closed_at":100, "complete":True, **kw}


def event(fid, cash, eid="e1", kind="realized_pnl", **kw):
    return {**SCOPE, "event_id":fid, "episode_id":eid, "kind":kind,
            "amount":cash, "currency":"USD", **kw}


def calc(rows, cash, **kw):
    return report(rows,cash,account="fixture",start=0,end=200,**kw)


class AnalyticsTests(unittest.TestCase):
    def test_partial_exits_and_costs(self):
        r=calc([episode()], [event("a","8"),event("b","-2"),
            event("c","-1",kind="fee"),event("d",".25",kind="funding")])
        s=r["strategies"][A]
        self.assertEqual(s["verified_net_pnl"],"5.25")
        self.assertEqual((s["closed_episodes"],s["wins"],s["win_rate"]),(1,1,"1"))

    def test_duplicate_events(self):
        e=event("a","3")
        r=calc([episode(),episode()],[e,e])
        self.assertEqual(r["verified_net_pnl"],"3")
        self.assertEqual(r["strategies"][A]["verified"],1)

    def test_conflicting_cross_episode_event(self):
        r=calc([episode(),episode("e2",B)], [event("a","3"),event("a","4","e2")])
        self.assertIsNone(r["verified_net_pnl"])
        self.assertEqual(r["strategies"][A]["unknown"],1)
        self.assertEqual(r["strategies"][B]["unknown"],1)
        self.assertIn("conflicting_event:a",r["warnings"])

    def test_incomplete_evidence(self):
        r=calc([episode(complete=False)],[event("a","3")])
        self.assertIsNone(r["strategies"][A]["win_rate"])
        self.assertEqual(r["strategies"][A]["unknown"],1)

    def test_breakeven_in_denominator(self):
        r=calc([episode(),episode("e2"),episode("e3"),episode("e4")],
            [event("a","3"),event("b","0","e2"),event("c","-1","e3"),event("d","2","e4")])
        s=r["strategies"][A]
        self.assertEqual((s["wins"],s["losses"],s["breakeven"],s["win_rate"]),(2,1,1,"0.5"))

    def test_unknown_strategy_separate(self):
        r=calc([episode(family="mark_rsi_reversal")],[event("a","3")])
        self.assertIsNone(r["strategies"][A]["verified_net_pnl"])
        self.assertEqual(r["strategies"]["historical_or_unknown"]["verified_net_pnl"],"3")

    def test_scope_and_date(self):
        r=calc([episode(),episode("e2",closed_at=200),episode("e3",mode="shadow"),
            episode("e4",account="other"),episode("e5",state="open")],
            [event("a","3"),event("b","5","e2"),event("c","6","e3",mode="shadow"),
             event("d","8","e4",account="other"),event("e","9","e5")])
        self.assertEqual(r["verified_net_pnl"],"3")

    def test_discrepancy_warning_only(self):
        r=calc([episode()],[event("a","3")],expected_net="4")
        self.assertEqual(r["severity"],"warning")
        self.assertIn("net_pnl_discrepancy",r["warnings"])
        self.assertEqual(r["execution_effect"],"none")
        self.assertEqual(r["verified_net_pnl"],"3")

    def test_invalid_numeric_evidence(self):
        for value in ("NaN","Infinity",3.0,"not-a-number"):
            with self.subTest(value=value):
                r=calc([episode()],[event("a",value)])
                self.assertIsNone(r["verified_net_pnl"])
                self.assertEqual(r["strategies"][A]["unknown"],1)

    def test_no_data_not_zero(self):
        r=calc([],[])
        self.assertIsNone(r["verified_net_pnl"])
        self.assertTrue(all(s["win_rate"] is None for s in r["strategies"].values()))


if __name__ == "__main__":
    unittest.main()
