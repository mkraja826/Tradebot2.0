import hashlib
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_chain import canonical
from approval_signed_release import DOMAIN
from approval_release_manager import ReleaseManager

class WorkerTests(unittest.TestCase):
    def test_running_commit_changes_only_after_restart(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            with sqlite3.connect(root/"retention.sqlite") as db:
                db.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
                db.execute("PRAGMA user_version=1")
            key=Ed25519PrivateKey.generate()
            pub=key.public_key().public_bytes_raw()
            def write(path,data):
                path.write_bytes(data)
                path.chmod(0o600)
            write(root/"release.pub",pub)
            write(root/"trusted-release.sha256",hashlib.sha256(pub).hexdigest().encode())
            application="import os,json\nfrom http.server import HTTPServer,BaseHTTPRequestHandler\nassert os.environ[\"RECOVER_ISOLATED\"]==\"1\"\nassert \"TEST_SECRET\" not in os.environ\nclass Health(BaseHTTPRequestHandler):\n    def do_GET(self):\n        self.send_response(200)\n        self.end_headers()\n        self.wfile.write(json.dumps({\"status\":\"ok\",\"commit\":os.environ[\"RECOVER_COMMIT\"]}).encode())\nHTTPServer((\"127.0.0.1\",int(os.environ[\"RECOVER_HEALTH_PORT\"])),Health).serve_forever()\n".encode()
            for commit in ("a"*40,"b"*40):
                release=root/"releases"/commit
                release.mkdir(parents=True)
                (release/"service.py").write_bytes(application)
                meta=root/"metadata"/commit
                meta.mkdir(parents=True)
                manifest={"commit":commit,"schema":1,"files":{"service.py":hashlib.sha256(application).hexdigest()}}
                write(meta/"manifest.json",canonical(manifest))
                write(meta/"manifest.sig",key.sign(DOMAIN+canonical(manifest)))
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0))
                port=sock.getsockname()[1]
            manager=ReleaseManager(d,{},"alice",None,None,port)
            active=root/"active"
            active.symlink_to("releases/"+"a"*40)
            def start():
                return subprocess.Popen([sys.executable,"-c","from approval_release_worker import serve; import sys; serve(sys.argv[1],int(sys.argv[2]),execute=True)",d,str(port)],cwd=Path(__file__).parent,env=dict(os.environ,TEST_SECRET="fixture"),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            def wait(proc,commit):
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    self.assertIsNone(proc.poll())
                    try:
                        if manager.health(commit): return
                    except OSError: pass
                    time.sleep(.05)
                self.fail("worker not ready")
            proc=start()
            try:
                wait(proc,"a"*40)
                active.unlink()
                active.symlink_to("releases/"+"b"*40)
                self.assertTrue(manager.health("a"*40))
                self.assertFalse(manager.health("b"*40))
                proc.terminate()
                proc.wait(timeout=5)
                proc=start()
                wait(proc,"b"*40)
                self.assertFalse(manager.health("a"*40))
            finally:
                if proc.poll() is None: proc.kill()
                proc.wait(timeout=5)
