import unittest
from pathlib import Path
from unittest.mock import patch
import gold_operational_provision as p

class DashboardProvisionTests(unittest.TestCase):
    def setUp(self):
        self.commit='a'*40
        self.unit=b'[Service]\nExecStart=/existing/python -B /existing/policy_bridge.py\nProtectSystem=strict\nReadWritePaths=/existing/data\n'
        root=Path(__file__).parent
        self.payload={source:(root/source).read_bytes() for source,_ in p.V23_DASHBOARD_SOURCES.values()}
    def test_bind_exact_package_and_preserve_existing_paths(self):
        def state(target):
            return {'sha256':p.V23_DASHBOARD_SOURCES[target.name][1]}
        with patch.object(p,'file_state',side_effect=state),patch.object(p,'bounded',return_value=self.unit),patch.object(p,'BRIDGE_UNIT_BASE_SHA',p.package._sha(self.unit)):
            files=p.v23_dashboard_files(self.payload,{'commit':self.commit})
        self.assertEqual(set(files),{p.BRIDGE_DIR/n for n in p.V23_DASHBOARD_SOURCES}|{p.SYSTEMD/'recover-strategy-policy-bridge.service'})
        for path,raw in files.items():
            if path==p.SYSTEMD/'recover-strategy-policy-bridge.service':continue
            self.assertIn(str(p.BASE_ROOT/p.release_name(self.commit)).encode(),raw)
            compile(raw,str(path),'exec')
            self.assertNotIn(b'V23_PACKAGE=None',raw)
        self.assertIn(b'from policy_bridge import RemoteRegistry',files[p.BRIDGE_DIR/'dashboard_launcher.py'])
    def test_unreviewed_baseline_refused(self):
        with patch.object(p,'file_state',return_value={'sha256':'0'*64}):
            with self.assertRaises(PermissionError):p.v23_dashboard_files(self.payload,{'commit':self.commit})
    def test_invalid_binding_refused(self):
        for raw in (b'',b'V23_PACKAGE=None V23_PACKAGE=None'):
            with self.assertRaises(ValueError):p.render_v23_dashboard_source(raw,self.commit)
        with self.assertRaises(ValueError):p.render_v23_dashboard_source(b'V23_PACKAGE=None','../invalid')

    def test_service_scope_addition_preserves_arguments_and_rejects_drift(self):
        with patch.object(p,'BRIDGE_UNIT_BASE_SHA',p.package._sha(self.unit)):
            out=p.render_v23_bridge_unit(self.unit)
            self.assertTrue(out.startswith(self.unit))
            self.assertEqual(out.count(b'ExecStart='),1)
            self.assertTrue(out.endswith(b'ReadWritePaths=/var/lib/recover-trading/gold-v23-execution\n'))
            self.assertEqual(p.render_v23_bridge_unit(out),out)
            with self.assertRaises(PermissionError):p.render_v23_bridge_unit(self.unit+b'#unreviewed change')
