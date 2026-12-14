"""Existing Unix peer boundary with isolated V2.2 and V2.3 policies."""
import unittest,tempfile,threading,socketserver,os
from pathlib import Path
from unittest.mock import patch
import gold_strategy_policy_bridge as bridge
from research.gold_v22.strategy_registry import Registry as V22Registry
from research.gold_v23.strategy_control import Registry as V23Registry,DEFAULTS,Conflict

class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.v22=V22Registry(self.root/'v22.sqlite');self.v22.initialize()
        self.v23=V23Registry(self.root/'v23.sqlite',account='12345',environment='delta_india_demo',symbol='XAUTUSD')
        self.v23.initialize(initial_modes={f:'enabled' for f in DEFAULTS})
    def server(self):
        path=str(self.root/'policy.sock');s=socketserver.UnixStreamServer(path,bridge.Handler)
        s.registry=self.v22;s.v23_registry=self.v23
        t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        self.addCleanup(lambda:(s.shutdown(),s.server_close(),t.join(timeout=3)))
        return path
    def test_legacy_protocol_and_v23_control_remain_isolated(self):
        old=self.v22.snapshot()
        with patch.object(bridge,'SOCKET',self.server()):
            client=bridge.remote_v23_registry('12345')
            self.assertEqual(client.snapshot()['revision'],0)
            f='mark_vwap_mean_reversion';risk=client.snapshot()['settings'][f]['risk_percent']
            r=client.change(f,'shadow',risk,expected_revision=0,actor='fixture-owner')
            self.assertEqual(r['revision'],1)
            with self.assertRaises(Conflict):client.change(f,'enabled',risk,expected_revision=0,actor='fixture-owner')
            self.assertEqual(client.history()[0]['family'],f)
            self.assertEqual(bridge.RemoteRegistry(bridge.DB).snapshot(),old)
        self.assertEqual(self.v22.snapshot(),old)
    def test_unconfigured_target_and_arbitrary_operation_are_rejected(self):
        with self.assertRaises(bridge.PolicyInvalid):bridge.dispatch(self.v22,{'op':'v23_snapshot'})
        with self.assertRaises(bridge.PolicyInvalid):bridge.dispatch(self.v22,{'op':'v23_execute_order'},self.v23)
        with self.assertRaises(bridge.PolicyInvalid):bridge.dispatch(self.v22,{'op':'v23_snapshot','path':'/etc/file'},self.v23)
    def test_foreign_peer_does_not_get_policy_data(self):
        path=self.server()
        with patch.object(bridge,'SOCKET',path),patch.object(bridge.os,'getuid',return_value=os.getuid()+1):
            with self.assertRaises(OSError):bridge.RemoteRegistry(bridge.DB).snapshot()
    def test_package_path_cannot_select_an_untrusted_source(self):
        with self.assertRaises(ValueError):bridge.v23_binding('/tmp/untrusted-package')
