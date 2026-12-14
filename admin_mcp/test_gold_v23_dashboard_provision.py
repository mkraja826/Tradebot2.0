import unittest
from pathlib import Path
from unittest.mock import patch
import gold_operational_provision as p

class DashboardProvisionTests(unittest.TestCase):
    def setUp(self):
        self.commit='a'*40
        root=Path(__file__).parent
        self.payload={source:(root/source).read_bytes() for source,_ in p.V23_DASHBOARD_SOURCES.values()}
    def test_bind_exact_package_and_preserve_existing_paths(self):
        def state(target):
            return {'sha256':p.V23_DASHBOARD_SOURCES[target.name][1]}
        with patch.object(p,'file_state',side_effect=state):
            files=p.v23_dashboard_files(self.payload,{'commit':self.commit})
        self.assertEqual(set(files),{p.BRIDGE_DIR/n for n in p.V23_DASHBOARD_SOURCES})
        for path,raw in files.items():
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
