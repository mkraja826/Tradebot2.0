import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from tempfile import TemporaryDirectory
from recover_trading import gold_v2_mark_controller as controller
from recover_trading import gold_v2_mark_runtime as runtime

class ManagementQualityDiagnostics(unittest.TestCase):
    def test_unusable_history_reason_is_visible_without_changing_result(self):
        c=object.__new__(controller.MarkController)
        c.enabled=True
        c.clock=lambda: 1800000000
        c.manage_cycle=Mock(return_value={"status":"market_data_unavailable"})
        seed={"signal_provenance":{"signal_source":controller.MARK_SOURCE}}
        with patch.object(controller,"outstanding",return_value=[("fixture",seed)]):
            c.episodes=object()
            r=c.cycle({},[],demo_as_of=1800000000)
        self.assertEqual(r,{"status":"market_data_unavailable","management_data_quality":"insufficient_history"})
        c.manage_cycle.assert_called_once()
        self.assertEqual(c.manage_cycle.call_args.args[0]["status"],"data_unusable")

    def test_other_results_unchanged(self):
        c=object.__new__(controller.MarkController)
        c.enabled=True
        c.clock=lambda: 1800000000
        c.episodes=object()
        seed={"signal_provenance":{"signal_source":controller.MARK_SOURCE}}
        for outcome in ("holding","closed","unresolved_management","management_dispatch"):
            result={"status":outcome,"attempted":False}
            c.manage_cycle=Mock(return_value=result)
            with patch.object(controller,"outstanding",return_value=[("fixture",seed)]):
                self.assertIs(c.cycle({},[],demo_as_of=1800000000),result)

    def test_quality_reason_is_serialized(self):
        c=Mock()
        c.enabled=False
        c.cycle.return_value={"status":"market_data_unavailable","management_data_quality":"insufficient_history"}
        with TemporaryDirectory() as d:
            loop=runtime.Loop(c,Mock(),Mock(),Path(d),clock=lambda:1800000000)
            with patch.object(runtime,"outstanding",return_value=[("fixture",{})]),patch.object(runtime,"collect",return_value=[]):
                event=loop.cycle()
            self.assertEqual(event["controller"]["management_data_quality"],"insufficient_history")
            self.assertEqual(event["controller"]["status"],"market_data_unavailable")
            self.assertEqual(event["execution_effect"],"none")
