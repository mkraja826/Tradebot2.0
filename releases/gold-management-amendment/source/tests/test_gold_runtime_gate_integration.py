import json,os
from unittest.mock import patch
from recover_trading.gold_runtime_gate import EntryGate
from test_gold_v2_mark_runtime import MarkLoopTests,envelope,NOW

class GateIntegrationTests(MarkLoopTests):
    def setUp(self):
        super().setUp()
        self.policy=self.root/"entry.json";self.lock=self.root/"entry.lock"
        self.lock.touch();self.lock.chmod(0o644)
        self.data=dict(version=1,symbol="XAUTUSD",environment="demo",commit_sha="a"*40,manifest_sha256="b"*64,generation=0,paused=False)
        self.policy.write_text(json.dumps(self.data));self.policy.chmod(0o644)
        self.gate=EntryGate("a"*40,"b"*64,root=self.root,trust_root=lambda _:None,owner=os.geteuid())
        self.loop.entry_gate=self.gate
    @patch("recover_trading.gold_v2_mark_runtime.outstanding",return_value=[])
    @patch("recover_trading.gold_v2_mark_runtime.observe_mark")
    def test_pause_prevents_dispatch(self,observe,owned):
        observe.return_value=envelope()
        self.gate.pause(self.gate.observe()["state_digest"])
        event=self.loop.cycle()
        self.assertEqual(event["controller"]["status"],"entry_scanning_paused")
        self.assertEqual(event["execution_effect"],"none")
        self.c.cycle.assert_not_called()
    @patch("recover_trading.gold_v2_mark_runtime.outstanding",return_value=[("cid",{})])
    @patch("recover_trading.gold_v2_mark_runtime.collect",return_value=[])
    def test_pause_preserves_owned_management(self,collect,owned):
        self.gate.pause(self.gate.observe()["state_digest"])
        self.c.cycle.return_value={"status":"reconciled"}
        self.assertEqual(self.loop.cycle()["controller"]["status"],"reconciled")
        self.c.cycle.assert_called_once_with({},[],demo_as_of=NOW)
    @patch("recover_trading.gold_v2_mark_runtime.outstanding",return_value=[])
    @patch("recover_trading.gold_v2_mark_runtime.observe_mark")
    def test_lock_held_during_dispatch(self,observe,owned):
        observe.return_value=envelope()
        state=self.gate.observe()["state_digest"]
        def dispatch(*args,**kw):
            with self.assertRaises(BlockingIOError):self.gate.pause(state)
            return {"status":"entry_dispatch"}
        self.c.cycle.side_effect=dispatch
        self.assertEqual(self.loop.cycle()["controller"]["status"],"entry_dispatch")
    @patch("recover_trading.gold_v2_mark_runtime.outstanding",return_value=[])
    @patch("recover_trading.gold_v2_mark_runtime.observe_mark")
    def test_missing_policy_denies_dispatch(self,observe,owned):
        self.policy.unlink()
        observe.return_value=envelope()
        self.assertEqual(self.loop.cycle()["controller"]["status"],"entry_scanning_paused")
        self.c.cycle.assert_not_called()
