"""Disposable Linux UID/socket acceptance. No production paths or mutations."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import ast
from unittest.mock import MagicMock,patch
import host_operations as host
import operation_ipc
from operation_ipc import call

class ReplyBudgetTests(unittest.TestCase):
    def test_checkpoint_budget_retains_kernel_reply_verification(self):
        import struct
        for method,operation,budget in [('execute','gold_checkpoint',600),('execute','gold_release_deploy',600),
                                        ('execute','gold_release_rollback',600),('plan','gold_checkpoint',240),
                                        ('execute','gold_resume',240),('status',None,240)]:
            with self.subTest(method=method,operation=operation):
                channel=MagicMock();channel.__enter__.return_value=channel
                credentials=[(socket.SOL_SOCKET,socket.SCM_CREDENTIALS,struct.pack('3i',1,0,0))]
                channel.recvmsg.return_value=(b'{"result":{"verified":true}}\n',credentials,0,None)
                with patch.object(operation_ipc.socket,'socket',return_value=channel):
                    self.assertEqual(call('/fixture',0,method,operation=operation),{'verified':True})
                self.assertEqual([c.args for c in channel.settimeout.call_args_list],[(budget,),(budget,)])
                channel.recvmsg.return_value=(b'{"result":{}}\n',[],0,None)
                with patch.object(operation_ipc.socket,'socket',return_value=channel):
                    with self.assertRaises(PermissionError):call('/fixture',0,method,operation=operation)

    def test_outer_connector_covers_opaque_execution_only(self):
        # Compile the actual dependency-free transport class without starting
        # FastMCP or importing the connector's server registration layer.
        path=Path(__file__).with_name('vm_connector.py')
        tree=ast.parse(path.read_text())
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='ControlClient')
        scope={'json':json,'socket':socket}
        scope['CONTROL']=ast.literal_eval(next(n.value for n in tree.body if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=='CONTROL' for t in n.targets)))
        exec(compile(ast.Module(body=[cls],type_ignores=[]),str(path),'exec'),scope)
        for method,budget in [('operation_execute',630),('operation_request',250),('operation_status',250),('execute',250)]:
            with self.subTest(method=method):
                channel=MagicMock();channel.__enter__.return_value=channel
                channel.makefile.return_value.__enter__.return_value.readline.return_value=b'{"result":{"receipt":true}}\n'
                with patch.object(socket,'socket',return_value=channel):
                    self.assertEqual(scope['ControlClient']().call(method,'opaque-request'),{'receipt':True})
                channel.settimeout.assert_called_once_with(budget)


@unittest.skipUnless(os.name=='posix' and getattr(os,'geteuid',lambda:1)()==0,'real Linux root/approval UID boundary')
class HostIPCTests(unittest.TestCase):
    def setUp(self):
        import pwd
        try:self.identity=pwd.getpwnam('recover-approval')
        except KeyError:self.skipTest('disposable acceptance identities not provisioned')
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name);os.chmod(self.path,0o755)
        self.listener=socket.socket(socket.AF_UNIX);self.addCleanup(self.listener.close)
        self.socket_path=self.path/'fixture.sock';self.listener.bind(str(self.socket_path));os.chmod(self.socket_path,0o666)
        # This disposable socket exposes an empty policy only. Production uses
        # root:recover-approval0660, checked separately by installation.
        self.listener.listen(1);self.listener.settimeout(10)
        self.errors=[]
        def server():
            try:
                with self.listener.accept()[0] as channel:
                    host.serve(channel,dict(units=[],configurations={},databases={},cleanup={}),'fixture',self.identity.pw_uid)
            except Exception as error:self.errors.append(type(error).__name__)
        self.thread=threading.Thread(target=server);self.thread.start()
        self.addCleanup(lambda:self.thread.join(timeout=10))

    def test_approval_uid_and_actual_root_reply_credentials(self):
        # CI checkouts may be under a private runner home. Give the separate
        # UID a read-only copy of the actual dependency-free client module.
        client=self.path/'operation_ipc.py';client.write_bytes(Path(operation_ipc.__file__).read_bytes());os.chmod(client,0o644)
        bootstrap=self.path
        program="import sys,json;sys.path.insert(0,"+repr(str(bootstrap))+");from operation_ipc import call;print(json.dumps(call("+repr(str(self.socket_path))+",0,'capabilities')))"
        def identity():
            os.setgroups([]);os.setgid(self.identity.pw_gid);os.setuid(self.identity.pw_uid)
        result=subprocess.run([sys.executable,'-I','-c',program],capture_output=True,text=True,timeout=15,preexec_fn=identity,cwd='/')
        self.assertEqual(result.returncode,0,result.stderr)
        report=json.loads(result.stdout);self.assertTrue(report['root_controller_connected']);self.assertEqual(report['services'],[])
        self.assertEqual(report['status'],'provisioning_required')
        self.thread.join(timeout=10);self.assertEqual(self.errors,[])

    def test_wrong_root_client_uid_is_rejected_by_kernel_peer_identity(self):
        with self.assertRaises((PermissionError,ConnectionError,OSError)):call(str(self.socket_path),0,'capabilities')
        self.thread.join(timeout=10);self.assertEqual(self.errors,['PermissionError'])


if __name__=='__main__':unittest.main()
