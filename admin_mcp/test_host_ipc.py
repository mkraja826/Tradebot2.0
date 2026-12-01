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
import host_operations as host
import operation_ipc
from operation_ipc import call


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
