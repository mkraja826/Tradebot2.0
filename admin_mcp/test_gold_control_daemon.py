"""Fixed-provider routing/activation rejection, with no live infrastructure."""
import os
from pathlib import Path
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from gold_control_daemon import RoutedAdapter,activated_socket
from gold_control_client import binding

C='a'*40;M='b'*64
class DaemonTests(unittest.TestCase):
    def test_baseline_replay_is_readonly_but_no_mutation_uses_readonly_adapter(self):
        runtime=Mock();readonly=Mock();adapter=RoutedAdapter(runtime,readonly,lambda:True)
        expected=binding('gold_reconcile',C,M)
        self.assertIs(adapter.observe(expected),readonly.observe.return_value)
        readonly.observe.assert_called_once_with(expected)
        for action in ('gold_postdeploy_verify','gold_checkpoint','gold_entry_pause','gold_resume','gold_release_deploy','gold_release_rollback'):
            request=binding(action,C,M);adapter.observe(request);runtime.observe.assert_called_with(request)
        adapter.exclusive(expected);runtime.exclusive.assert_called_once_with(expected)
        adapter.apply(expected,state_digest=M);runtime.apply.assert_called_once_with(expected,state_digest=M)
    def test_candidate_reconciliation_uses_actual_runtime(self):
        runtime=Mock();readonly=Mock();adapter=RoutedAdapter(runtime,readonly,lambda:False)
        expected=binding('gold_reconcile',C,M);adapter.observe(expected)
        runtime.observe.assert_called_once_with(expected);readonly.observe.assert_not_called()
    def test_activation_requires_exact_root_systemd_identity(self):
        for uid,pid,count in ((1,str(os.getpid()),'1'),(0,'0','1'),(0,str(os.getpid()),'2')):
            with self.subTest(uid=uid,pid=pid,count=count),patch('os.geteuid',return_value=uid),patch.dict(os.environ,{'LISTEN_PID':pid,'LISTEN_FDS':count},clear=True):
                with self.assertRaises(PermissionError):activated_socket()
    def test_activation_checks_path_protocol_and_listening_state(self):
        for values in ((socket.AF_INET,socket.SOCK_STREAM,'/run/recover-gold-ops/control.sock',1),
                       (socket.AF_UNIX,socket.SOCK_DGRAM,'/run/recover-gold-ops/control.sock',1),
                       (socket.AF_UNIX,socket.SOCK_STREAM,'/tmp/untrusted.sock',1),
                       (socket.AF_UNIX,socket.SOCK_STREAM,'/run/recover-gold-ops/control.sock',0)):
            family,kind,path,listening=values
            sock=Mock(family=family,type=kind);sock.getsockname.return_value=path;sock.getsockopt.return_value=listening
            with self.subTest(values=values),patch('os.geteuid',return_value=0),patch.dict(os.environ,{'LISTEN_PID':str(os.getpid()),'LISTEN_FDS':'1'},clear=True),patch('gold_control_client.protected_socket'),patch('socket.socket',return_value=sock):
                with self.assertRaises(PermissionError):activated_socket()
                sock.close.assert_called_once()
    def test_valid_activation_uses_inherited_socket_only(self):
        sock=Mock(family=socket.AF_UNIX,type=socket.SOCK_STREAM)
        sock.getsockname.return_value='/run/recover-gold-ops/control.sock';sock.getsockopt.return_value=1
        with patch('os.geteuid',return_value=0),patch.dict(os.environ,{'LISTEN_PID':str(os.getpid()),'LISTEN_FDS':'1'},clear=True),patch('gold_control_client.protected_socket'),patch('socket.socket',return_value=sock) as create:
            self.assertIs(activated_socket(),sock);create.assert_called_once_with(fileno=3)
    def test_service_uses_existing_venv_and_gold_only_environment(self):
        root=Path(__file__).parent
        unit=(root/'systemd/recover-gold-control.service').read_text()
        self.assertIn('/opt/recover-admin-v2/venv/bin/python -I -B ',unit)
        self.assertEqual([s for s in unit.splitlines() if s.startswith('EnvironmentFile=')],['EnvironmentFile=/etc/recover-trading/gold-v2-demo.env'])
        self.assertIn('ReadOnlyPaths=/var/lib/recover-trading ',unit)
        self.assertNotIn('Restart=',unit)

if __name__=='__main__':unittest.main()
