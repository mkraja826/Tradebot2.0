import unittest
from unittest.mock import Mock, patch
from btc_v2_research.okx_engine_adapter import Intelligence
from btc_v2_research.unified_intelligence import Registry

class RuntimeAcceptance(unittest.TestCase):
    def test_adapter_lifecycle(self):
        runtime=Mock()
        adapter=Intelligence(runtime)
        adapter.start()
        runtime.start.assert_called_once_with()
        adapter.close()
        runtime.close.assert_called_once_with()

    def test_stale_candles_rejected(self):
        with self.assertRaises(ValueError):
            Intelligence(Mock()).evaluate({"asof":1},clock=lambda:100)

    def test_scoring_interface(self):
        runtime=Mock()
        runtime.registry=Registry()
        generation=runtime.registry.reset_market()
        row=dict(event_time=99,available_at=99,local_window_observed=True,delta_ratio=0.2)
        runtime.registry.publish("flow",row,99,generation)
        candles=dict(asof=99,five=[],fifteen=[],hour=[])
        with patch("btc_v2_research.okx_engine_adapter.signal",return_value={"status":"observed"}), patch("btc_v2_research.okx_engine_adapter.evaluate",return_value={}) as score:
            result=Intelligence(runtime).evaluate(candles,clock=lambda:100)
        args=score.call_args.args
        self.assertEqual(args[2].at(100,30),row)
        self.assertIsNone(args[3].at(100,30))
        self.assertIsNone(score.call_args.kwargs["liquidations"])
        self.assertFalse(result["execution_eligible"])
        self.assertFalse(result["weighted"]["exchange_completeness_verified"])
