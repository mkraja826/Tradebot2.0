import unittest
from dataclasses import asdict,replace
from research.gold_v23.tests import test_independent_strategy_matrix as fixtures
from research.gold_v23.management_evidence import explain_position,capture

class Management(unittest.TestCase):
    def test_all_managers(self):
        for case in fixtures.scenarios():
            for sign in (1,-1):
                c,e,candidate,p,pos=fixtures.Matrix().prepared(case,sign)
                for obj,update in [(pos,c.trail),(pos,c.exit_update),
                              (replace(pos,current_stop=c.protected_stop),c.target_update)]:
                    before=c.module.manage(obj,update,tick=e.tick)
                    details=explain_position(obj,update,e.tick)
                    self.assertEqual(details["native"],asdict(before))
                    self.assertEqual(c.module.manage(obj,update,tick=e.tick),before)

    def test_ambiguous(self):
        event=capture(dict(dispatch=("internal","update_stop"),
                      receipt=dict(status="unknown",transport_attempted=True)),{})
        self.assertTrue(event["submitted"])
        self.assertIsNone(event["acknowledged"])
        self.assertNotIn("internal",str(event))

    def test_ack_and_hold(self):
        self.assertIsNone(capture({}, {})["acknowledged"])
        x=capture(dict(receipt=dict(status="acknowledged",transport_attempted=True)),{})
        self.assertTrue(x["acknowledged"])
