"""Read-only monitoring grants never confer service mutation permission."""
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import host_operations as host


class HostDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.service='recover-btc-v3-demo.service'
        self.cfg=dict(version=1,units=[],diagnostic_units=[self.service],
                      configurations={},databases={},cleanup={},
                      approval_database='/var/lib/recover-approval/passkeys.sqlite')
        self.controller=host.Host(self.cfg)

    def test_diagnostic_scope_does_not_authorize_start_stop_or_restart(self):
        with patch.object(host,'run',return_value=SimpleNamespace(stdout='error synthetic\nhealthy\n',stderr='')), \
             patch.object(host,'service_state',return_value=dict(ActiveState='active')):
            result=self.controller.diagnostics(self.service)
        self.assertEqual(result['journal_status'],'readable')
        self.assertEqual(result['counts']['error'],1)
        self.assertNotIn('synthetic',str(result))
        for action in ('start','stop','restart'):
            with self.assertRaises(PermissionError):
                self.controller.resource('host_service',dict(service=self.service,action=action))

    def test_unprovisioned_monitoring_is_explicit_without_root_subprocess(self):
        with patch.object(host,'run') as run:
            result=self.controller.diagnostics('recover-gold-v2-mark-demo.service')
        self.assertEqual(result['journal_status'],'not_provisioned')
        run.assert_not_called()

    def test_journal_failures_and_permission_messages_are_sanitized(self):
        error=subprocess.CalledProcessError(1,['journalctl'],stderr='synthetic-secret')
        with patch.object(host,'run',side_effect=error):
            result=self.controller.diagnostics(self.service)
        self.assertEqual(result['journal_status'],'unavailable')
        self.assertNotIn('synthetic-secret',str(result))
        with patch.object(host,'run',return_value=SimpleNamespace(stdout='',stderr='Permission denied synthetic-secret')):
            result=self.controller.diagnostics(self.service)
        self.assertEqual(result['journal_status'],'permission_denied')
        self.assertNotIn('synthetic-secret',str(result))

    def test_legacy_config_and_separate_diagnostic_config_validate(self):
        for cfg in (self.cfg,{k:v for k,v in self.cfg.items() if k!='diagnostic_units'}):
            with patch.object(host,'document',return_value=cfg):
                self.assertEqual(host.configuration(),cfg)
        for entries in (['ssh.service'],[self.service,self.service],['recover-fixture.service;id']):
            with patch.object(host,'document',return_value=dict(self.cfg,diagnostic_units=entries)):
                with self.assertRaises(ValueError):host.configuration()

    def test_btc_connector_routes_to_read_only_host_handler(self):
        import tb2_admin
        handlers={};server=Mock();manager=Mock()
        server.tool.side_effect=lambda:lambda function:handlers.setdefault(function.__name__,function)
        tb2_admin.register(server,operation_manager=manager)
        handlers['btc_v3_logs'](15)
        manager.inspect.assert_called_once_with('diagnostics',dict(service=self.service,minutes=15))
        manager.request.assert_not_called()
        manager.execute.assert_not_called()
        with self.assertRaises(ValueError):handlers['btc_v3_logs'](0)


if __name__=='__main__':unittest.main()
