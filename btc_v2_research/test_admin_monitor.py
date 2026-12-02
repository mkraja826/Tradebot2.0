import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from btc_v2_research import admin_monitor as monitor


class MonitorTests(unittest.TestCase):
    def test_intelligence_diagnostic_reasons_survive_without_private_fields(self):
        value=dict(intelligence_diagnostics=dict(provider='bybit_public',stream_active=True,
            feature_diagnostics=dict(liquidations=dict(status='unavailable',reason='no_recent_events_or_incomplete_window'),
                                     macro=dict(status='unavailable',reason='provider_not_configured'),
                                     api_key='must_not_escape')))
        result=monitor.sanitized(value)
        self.assertEqual(result['intelligence_diagnostics']['feature_diagnostics']['macro']['reason'],'provider_not_configured')
        self.assertNotIn('must_not_escape',json.dumps(result))
    def test_adaptive_qa_fields_survive(self):
        value=dict(conditions=dict(confirmation=False,cooldown=True,market_freshness=True),
            failed_conditions=["confirmation"],selected_quantity=16,cooldown_remaining=0,
            immediate_confirmation=False,raw_bullish=36,raw_bearish=8,allocation_per_entry="0.05",
            api_key="private")
        result=monitor.sanitized(value)
        self.assertEqual(result["conditions"],value["conditions"])
        self.assertEqual(result["selected_quantity"],16)
        self.assertEqual(result["raw_bullish"],36)
        self.assertNotIn("api_key",result)
    def test_registration_has_only_fixed_read_tools(self):
        names=[]
        class Server:
            def tool(self):return lambda fn:names.append(fn.__name__)
        monitor.register(Server())
        self.assertEqual(names,["btc_v3_health","btc_v3_logs","btc_v3_qa_report"])
    def test_health_never_accepts_a_service_argument(self):
        with patch.object(monitor.subprocess,"run",return_value=SimpleNamespace(
            stdout="MainPID=123\nActiveState=active\nUnknown=private\n",returncode=0)) as run:
            result=monitor.btc_v3_health()
        self.assertEqual(run.call_args.args[0][2],monitor.SERVICE)
        self.assertNotIn("Unknown",result["fields"])
        self.assertEqual(result["execution_effect"],"none")
    @unittest.skipUnless(os.name=="posix","secure export reader targets Linux")
    def test_export_filters_private_fields_and_rejects_stale_data(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"report.json"
            path.write_text(json.dumps(dict(service=monitor.SERVICE,updated_at=100,
                health=dict(execution_eligible=False,api_key="secret",account_id="private"),events=[])))
            os.chmod(path,0o600)
            result=monitor.read_export(path,clock=lambda:110)
            self.assertEqual(result["health"],dict(execution_eligible=False))
            with self.assertRaises(ValueError):monitor.read_export(path,clock=lambda:281)
    def test_logs_are_aggregate_and_bounded(self):
        with patch.object(monitor.subprocess,"run",return_value=SimpleNamespace(
            stdout='{"error_type":"TimeoutError","secret":"must not escape"}\n',stderr="",returncode=0)):
            result=monitor.btc_v3_logs(30)
        self.assertEqual(result["failure_events"],1)
        self.assertNotIn("secret",json.dumps(result))
        with self.assertRaises(ValueError):monitor.btc_v3_logs(0)

    def test_empty_journal_with_permission_warning_is_not_reported_readable(self):
        with patch.object(monitor.subprocess,"run",return_value=SimpleNamespace(
            stdout="",stderr="You are not seeing messages from other users",returncode=0)):
            self.assertFalse(monitor.btc_v3_logs()["readable"])

    def test_admin_patch_preparation_is_reviewable_and_does_not_modify_source(self):
        from btc_v2_research.deploy.prepare_admin_monitor import prepare,ADMIN_BASE
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=root/"source";source.mkdir();(source/"admin_mcp").mkdir()
            original=b"def register(server, release_manager=None, operation_manager=None):\n    pass\n"
            (source/"admin_mcp/tb2_admin.py").write_bytes(original)
            with patch("btc_v2_research.deploy.prepare_admin_monitor.subprocess.check_output",
                       side_effect=[ADMIN_BASE+"\n",original]):
                result=prepare(source,root/"candidate")
            self.assertEqual((source/"admin_mcp/tb2_admin.py").read_bytes(),original)
            self.assertIn("register_btc_v3(server)",(root/"candidate/tb2_admin.py").read_text())
            self.assertEqual(result["admin_base"],ADMIN_BASE)


if __name__=="__main__":unittest.main()
