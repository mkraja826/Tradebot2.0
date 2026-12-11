"""Fixed-provider routing/activation rejection, with no live infrastructure."""
import os
from pathlib import Path
import socket
import pwd
import configparser
import json
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from contextlib import ExitStack
from gold_control_daemon import RoutedAdapter,activated_socket,evidence_process,providers,serve_loop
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
    def test_existing_daemon_refreshes_reporting_every_sixty_seconds(self):
        now=[0];calls=[0];listener=Mock();backend=SimpleNamespace(reporting=Mock())
        def accept():
            calls[0]+=1
            if calls[0]==1:now[0]=30;raise socket.timeout()
            if calls[0]==2:now[0]=60;raise socket.timeout()
            raise StopIteration()
        listener.accept.side_effect=accept
        with patch('gold_reporting_snapshot.publish') as publish:
            with self.assertRaises(StopIteration):serve_loop(listener,backend,clock=lambda:now[0])
            self.assertEqual(publish.call_count,2)
            self.assertTrue(all(call.args==(backend.reporting,) for call in publish.call_args_list))
    def test_service_uses_existing_venv_and_gold_only_environment(self):
        root=Path(__file__).parent
        unit=(root/'systemd/recover-gold-control.service').read_text()
        self.assertIn('/opt/recover-admin-v2/venv/bin/python -I -B ',unit)
        self.assertEqual([s for s in unit.splitlines() if s.startswith('EnvironmentFile=')],['EnvironmentFile=/etc/recover-trading/gold-v2-demo.env'])
        self.assertIn('ReadOnlyPaths=/var/lib/recover-trading ',unit)
        self.assertNotIn('Restart=',unit)
    def test_evidence_drops_identity_and_uses_existing_gold_interpreter_without_root_broker_imports(self):
        with patch('gold_control_daemon.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'{"execution_effect":"none"}')) as run:
            self.assertEqual(evidence_process(Path('/verified/package'),Path('/owned/journals'),{'PRIVATE_FIXTURE':'not-logged'},999,998),{'execution_effect':'none'})
        args,kw=run.call_args
        self.assertEqual(args[0][:4],['/usr/bin/python3','-I','-B','-c'])
        self.assertEqual((kw['user'],kw['group'],kw['extra_groups']),(999,998,[]))
        self.assertEqual(set(kw['env']),{'PRIVATE_FIXTURE','PATH','LANG'})
        self.assertNotIn('not-logged',str(args));self.assertEqual(kw['timeout'],50)
    def test_private_child_errors_and_invalid_output_are_not_forwarded(self):
        for status,raw in ((1,b'private fixture diagnostic'),(0,b'[]'),(0,b'{"a":1,"a":2}'),(0,b'x'*32769)):
            with self.subTest(status=status,size=len(raw)),patch('gold_control_daemon.subprocess.run',return_value=SimpleNamespace(returncode=status,stdout=raw,stderr=b'private fixture diagnostic')):
                with self.assertRaisesRegex(RuntimeError,'^Gold service-identity evidence unavailable$'):
                    evidence_process(Path('/verified/package'),Path('/owned/journals'),{},999,998)
    def test_provider_assembly_verifies_materialized_code_before_service_identity_probe(self):
        import json
        import gold_release_registry as registry
        from gold_release_switch import release_name
        policy=dict(commit=C,manifest_sha256=M,base_manifest_sha256='c'*64)
        envelope=dict(admin_commit='d'*40,admin_manifest_sha256='e'*64)
        release=dict(integrity_verified=True,signature_verified=True,registered=True)
        def read(path,limit):
            doc=policy if path==registry.POLICY else envelope if path==registry.ADMIN_BINDING_POLICY else dict(commit=envelope['admin_commit'],source='committed_git_objects')
            return json.dumps(doc).encode()
        with ExitStack() as stack:
            for name,value in {
                'os.geteuid':lambda:0,'pwd.getpwnam':lambda name:SimpleNamespace(pw_uid=999,pw_gid=998),
                'gold_release_registry.bounded':read,
                'gold_release_registry.Registry':Mock(return_value=Mock(inspect=Mock(return_value=release))),
                'gold_release_registry.OperationalReview':Mock(return_value=Mock(inspect=Mock(return_value={}))),
                'gold_runtime_gate.EntryGate':Mock(return_value=SimpleNamespace(root=Path('/fixture-control'))),
                'gold_control_backend.RuntimeObservation':Mock(return_value=Mock()),
                'gold_control_backend.RuntimeAdapter':lambda *a,**kw:SimpleNamespace(probe=kw['probe']),
                'gold_reporting_session.ReportingSession':Mock(),
            }.items():stack.enter_context(patch(name,value))
            stack.enter_context(patch.dict(os.environ,{'RECOVER_GOLD_V2_ACCOUNT':'123'},clear=True))
            verify=stack.enter_context(patch('gold_operational_provision.verify_target'))
            child=stack.enter_context(patch('gold_control_daemon.evidence_process',return_value={'execution_effect':'none'}))
            backend=providers();self.assertEqual(backend.adapter.runtime.probe(),{'execution_effect':'none'})
            target=registry.BASE_ROOT/release_name(C)
            verify.assert_called_once_with(target,policy)
            self.assertEqual(child.call_args.args[0],target)
            self.assertEqual(child.call_args.args[-2:],(999,998))
            child.reset_mock();verify.side_effect=PermissionError('fixture mutation')
            with self.assertRaises(PermissionError):backend.adapter.runtime.probe()
            child.assert_not_called()
    @unittest.skipUnless(os.geteuid()==0,'disposable root identity-drop acceptance required')
    def test_actual_child_uid_drop_without_exchange_or_credentials(self):
        try:service=pwd.getpwnam('recover-approval')
        except KeyError:self.skipTest('disposable acceptance identities not provisioned')
        self.assertNotEqual(service.pw_uid,0)
        # Only the child body is a fixture. The subprocess privilege drop,
        # isolated existing interpreter and JSON transport are real.
        code='import os,json;print(json.dumps(dict(uid=os.geteuid(),gid=os.getegid(),groups=os.getgroups())))'
        with patch('gold_control_daemon.PROBE_CODE',code):
            result=evidence_process(Path('/unused-fixture'),Path('/unused-fixture'),{},service.pw_uid,service.pw_gid)
        self.assertEqual(result,dict(uid=service.pw_uid,gid=service.pw_gid,groups=[]))

    @unittest.skipUnless(os.geteuid()==0 and os.environ.get('RECOVER_GOLD_CONTROL_SYSTEMD_TESTS')=='1',
                         'disposable systemd identity-drop acceptance required')
    def test_reviewed_service_sandbox_can_drop_uid_without_child_capabilities(self):
        service=pwd.getpwnam('recover-approval')
        self.assertNotEqual(service.pw_uid,0)
        unit=configparser.ConfigParser(interpolation=None)
        unit.read(Path(__file__).parent/'systemd/recover-gold-control.service')
        settings=unit['Service']
        # Use the actual reviewed privilege/sandbox settings, without credentials,
        # production writable paths, control socket or broker interfaces.
        names=('User','Group','NoNewPrivileges','ProtectSystem','ProtectHome','PrivateTmp',
               'ProtectKernelTunables','ProtectKernelModules','ProtectControlGroups',
               'LockPersonality','RestrictSUIDSGID','RestrictRealtime','RestrictAddressFamilies',
               'CapabilityBoundingSet','AmbientCapabilities')
        args=['systemd-run','--unit=recover-gold-uid-acceptance-'+str(os.getpid()),
              '--wait','--pipe','--collect']
        for name in names:args.extend(('--property',name+'='+settings[name]))
        child="""import os,json
from pathlib import Path
fields=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
print(json.dumps(dict(uid=os.geteuid(),gid=os.getegid(),groups=os.getgroups(),
 caps={k:int(fields[k].strip(),16) for k in ('CapEff','CapPrm','CapAmb')})))"""
        parent=('import subprocess;'
                'r=subprocess.run(["/usr/bin/python3","-I","-B","-c",'+repr(child)+'],user='+str(service.pw_uid)+
                ',group='+str(service.pw_gid)+',extra_groups=[],capture_output=True,text=True,check=True);print(r.stdout)')
        args.extend(('/usr/bin/python3','-I','-B','-c',parent))
        result=subprocess.run(args,capture_output=True,text=True,timeout=30,check=True)
        observed=json.loads(result.stdout)
        self.assertEqual(observed,dict(uid=service.pw_uid,gid=service.pw_gid,groups=[],
                                      caps=dict(CapEff=0,CapPrm=0,CapAmb=0)))

if __name__=='__main__':unittest.main()
