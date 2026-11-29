import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
import test_approval_http
import approval_execution
import approval_executor

class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.h=test_approval_http.HttpTests("test_review")
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.f=self.h.f
        with closing(sqlite3.connect(self.h.path)) as db:
            approval_execution.initialize(db)
        self.binding={"request_id":self.f.rid,"fingerprint":self.f.fp}
    def assertion(self,count=1):
        s,opts,_=self.h.call("options",self.binding)
        self.assertEqual(s,200)
        self.f.opts=opts
        return dict(self.binding,challenge=opts["challenge"],response=self.f.assertion(count=count))
    def dry(self):
        with closing(sqlite3.connect(self.h.path,timeout=10)) as db:
            return approval_executor.dry_run(db,self.f.policy,"alice",self.f.rid,self.f.fp,"a"*40)
    def test_passkey_isolated_activation(self):
        import tempfile,hashlib
        from pathlib import Path
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        import approval_intent
        from approval_activation_executor import execute
        from approval_signed_release import DOMAIN
        from approval_audit_chain import canonical
        with tempfile.TemporaryDirectory(dir="/tmp") as d, closing(sqlite3.connect(self.h.path)) as db:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            with closing(sqlite3.connect(root/"retention.sqlite")) as state:
                state.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
                state.execute("PRAGMA user_version=1")
                state.commit()
            commit="a"*40
            release=root/"releases"/commit
            release.mkdir(parents=True)
            (release/"service.py").write_bytes(b"fixture")
            key=Ed25519PrivateKey.generate()
            pub=key.public_key().public_bytes_raw()
            pin=root/"trusted-release.sha256"
            pin.write_text(hashlib.sha256(pub).hexdigest())
            pin.chmod(0o600)
            manifest={"commit":commit,"schema":1,"files":{"service.py":hashlib.sha256(b"fixture").hexdigest()}}
            sig=key.sign(DOMAIN+canonical(manifest))
            self.f.policy["allowed_actions"]=list(self.f.policy["allowed_actions"])+["activate_isolated"]
            rid,fp=approval_intent.create(db,self.f.policy,"alice","activate_isolated",{"commit_sha":commit,"root":d})
            self.binding={"request_id":rid,"fingerprint":fp}
            args=(db,self.f.policy,"alice",rid,fp,commit,d,manifest,sig,pub)
            with self.assertRaises(PermissionError): execute(*args)
            self.assertFalse((root/"active").exists())
            self.assertEqual(self.h.call("complete",self.assertion())[0],200)
            with self.assertRaises(PermissionError): approval_executor.dry_run(db,self.f.policy,"alice",rid,fp,commit)
            with self.assertRaises(PermissionError): execute(*args[:5],"b"*40,*args[6:])
            self.assertTrue(execute(*args)["executed"])
            self.assertEqual((root/"active").resolve(),release)
            with self.assertRaises(PermissionError): execute(*args)
            self.assertEqual(db.execute("SELECT event FROM execution_audit WHERE request_id=? ORDER BY event_id",(rid,)).fetchall(),[("claimed",),("succeeded",)])
            from approval_release_manager import ReleaseManager,handlers
            from http.server import HTTPServer,BaseHTTPRequestHandler
            from threading import Thread
            import json
            target="b"*40
            next_release=root/"releases"/target
            next_release.mkdir()
            (next_release/"service.py").write_bytes(b"fixture2")
            next_manifest={"commit":target,"schema":1,"files":{"service.py":hashlib.sha256(b"fixture2").hexdigest()}}
            next_sig=key.sign(DOMAIN+canonical(next_manifest))
            class Health(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps({"status":"ok","commit":target}).encode())
            self.f.policy["allowed_actions"].append("upgrade_isolated")
            with HTTPServer(("127.0.0.1",0),Health) as server:
                thread=Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    manager=ReleaseManager(d,self.f.policy,"alice",lambda:sqlite3.connect(self.h.path),lambda sha:(next_manifest,next_sig,pub),server.server_port)
                    tools=handlers(manager)
                    req=tools["request_release"]("upgrade_isolated",target,commit)
                    self.binding={k:req[k] for k in ("request_id","fingerprint")}
                    with self.assertRaises(PermissionError): tools["execute_release"](**self.binding,action="upgrade_isolated")
                    self.assertEqual(self.h.call("complete",self.assertion(count=2))[0],200)
                    self.assertEqual(tools["execute_release"](**self.binding,action="upgrade_isolated")["status"],"succeeded")
                    self.assertEqual((root/"active").resolve(),next_release)
                    self.assertFalse(manager.health(commit))
                    with self.assertRaises(ValueError): tools["execute_release"](**self.binding,action="upgrade_isolated")
                    from unittest.mock import patch
                    from approval_rollback_issue import issue
                    rollback_key=Ed25519PrivateKey.generate()
                    (root/"trusted-rollback.pub").write_bytes(rollback_key.public_key().public_bytes_raw())
                    (root/"trusted-rollback.pub").chmod(0o600)
                    self.f.policy["allowed_actions"].append("rollback_version")
                    manager.rollback_connect=manager.connect
                    manager.rollback_peer=("fixture",123)
                    manager.release_provider=lambda sha:(manifest,sig,pub)
                    req=tools["request_release"]("rollback_version",commit,target)
                    self.binding={k:req[k] for k in ("request_id","fingerprint")}
                    def signer(path,uid,operator,rid,fp,*args,**kwargs):
                        with closing(manager.connect()) as ledger:
                            return issue(ledger,self.f.policy,operator,rid,fp,rollback_key.private_bytes_raw())
                    with patch("approval_release_manager.submit",side_effect=signer):
                        with self.assertRaises(PermissionError): tools["execute_release"](**self.binding,action="rollback_version")
                        import approval_webauthn
                        opts=approval_webauthn.options(db,self.f.policy,"alice",self.binding["request_id"],self.binding["fingerprint"])
                        self.f.opts=opts
                        approval_webauthn.complete(db,self.f.policy,"alice",self.binding["request_id"],self.binding["fingerprint"],opts["challenge"],self.f.assertion(count=3))
                        target=commit
                        self.assertEqual(tools["execute_release"](**self.binding,action="rollback_version")["status"],"succeeded")
                        self.assertEqual((root/"active").resolve(),release)
                        with self.assertRaises(PermissionError): tools["execute_release"](**self.binding,action="rollback_version")
                finally:
                    server.shutdown()
                    thread.join(3)

    def test_full_chain(self):
        self.assertEqual(self.h.call()[0],200)
        with self.assertRaises(PermissionError): self.dry()
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        self.assertFalse(self.dry()["executed"])
        with self.assertRaises(PermissionError): self.dry()
    def test_concurrent_assertions(self):
        body=self.assertion()
        token=self.h.token()
        barrier=Barrier(4,timeout=10)
        def attempt(_):
            barrier.wait()
            return self.h.call("complete",body,token=token)[0]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(attempt,range(4)))
        self.assertEqual(sorted(results),[200,403,403,403])
        with closing(sqlite3.connect(self.h.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recorded_approvals").fetchone()[0],1)
    def test_invalid_signature_no_execution(self):
        body=self.assertion()
        body["response"]=self.f.assertion(bad=True)
        self.assertNotEqual(self.h.call("complete",body)[0],200)
        with self.assertRaises(PermissionError): self.dry()
    def test_no_http_mutation_routes(self):
        for route in ("execute","deploy","restart","claim","issue","outcome"):
            self.assertEqual(self.h.call(route)[0],404)
    def test_revoked_operator_after_approval(self):
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        self.f.policy["operators"].remove("alice")
        with self.assertRaises(PermissionError): self.dry()
    def test_concurrent_end_to_end_claim(self):
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        barrier=Barrier(4,timeout=10)
        def attempt(_):
            barrier.wait()
            try: return self.dry()["status"]
            except PermissionError: return "denied"
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sorted(pool.map(attempt,range(4))),["denied"]*3+["dry_run_completed"])
        with closing(sqlite3.connect(self.h.path)) as db:
            self.assertEqual(db.execute("SELECT event FROM execution_audit ORDER BY event_id").fetchall(),[("claimed",),("dry_run_completed",)])

    def rollback_binding(self):
        import approval_intent
        self.f.policy["allowed_actions"]=list(self.f.policy["allowed_actions"])+["rollback_version"]
        with closing(sqlite3.connect(self.h.path)) as db:
            rid,fp=approval_intent.create(db,self.f.policy,"alice","rollback_version",{"commit_sha":"b"*40,"from_commit":"a"*40,"root":"/tmp/isolated"})
        self.binding={"request_id":rid,"fingerprint":fp}
    def issue_rollback(self,key):
        from approval_rollback_issue import issue
        with closing(sqlite3.connect(self.h.path)) as db:
            return issue(db,self.f.policy,"alice",self.binding["request_id"],self.binding["fingerprint"],key.private_bytes_raw())
    def test_rollback_passkey_and_replay(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_rollback_authorization import DOMAIN
        from approval_audit_chain import canonical
        self.rollback_binding()
        key=Ed25519PrivateKey.generate()
        with self.assertRaises(PermissionError): self.issue_rollback(key)
        self.protected_fixture_approve()
        auth,sig=self.issue_rollback(key)
        key.public_key().verify(sig,DOMAIN+canonical(auth))
        self.assertEqual((auth["from"],auth["to"],auth["root"]),("a"*40,"b"*40,"/tmp/isolated"))
        with self.assertRaises(PermissionError): self.issue_rollback(key)
    def test_rollback_revoked_credential(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.rollback_binding()
        self.protected_fixture_approve()
        with closing(sqlite3.connect(self.h.path)) as db:
            db.execute("DELETE FROM credentials WHERE operator='alice'")
            db.commit()
        with self.assertRaises(PermissionError): self.issue_rollback(Ed25519PrivateKey.generate())
    def test_deploy_approval_not_rollback(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.assertEqual(self.h.call("complete",self.assertion())[0],200)
        self.f.policy["allowed_actions"]=list(self.f.policy["allowed_actions"])+["rollback_version"]
        with self.assertRaises(PermissionError): self.issue_rollback(Ed25519PrivateKey.generate())

    def test_rollback_ipc_cross_process(self):
        import os,sys,socket,subprocess,json
        from approval_rollback_ipc import submit
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.rollback_binding()
        self.protected_fixture_approve()
        key=Ed25519PrivateKey.generate()
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path=d+"/sock"
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
                listener.bind(path)
                listener.listen()
                code="""import socket,sys,sqlite3,json
from approval_rollback_ipc import handle
s=socket.socket(fileno=int(sys.argv[1]))
for i in range(2):
    c,_=s.accept()
    with c,sqlite3.connect(sys.argv[2]) as db:
        try: handle(c,db,json.loads(sys.argv[3]),bytes.fromhex(sys.argv[4]),int(sys.argv[5]))
        except PermissionError: pass
"""
                policy={"operators":["alice"],"allowed_actions":["rollback_version"]}
                proc=subprocess.Popen([sys.executable,"-c",code,str(listener.fileno()),str(self.h.path),json.dumps(policy),key.private_bytes_raw().hex(),str(os.geteuid())],pass_fds=(listener.fileno(),),cwd=__import__("pathlib").Path(__file__).resolve().parent)
                try:
                    args=(path,os.geteuid(),"alice",self.binding["request_id"],self.binding["fingerprint"],key.public_key().public_bytes_raw(),"/tmp/isolated","a"*40,"b"*40)
                    auth,_=submit(*args)
                    self.assertEqual(auth["nonce"],self.binding["request_id"])
                    with self.assertRaises(ValueError): submit(*args)
                    self.assertEqual(proc.wait(timeout=5),0)
                finally:
                    if proc.poll() is None: proc.kill(); proc.wait()

    def test_protected_assertion_ipc(self):
        import os,socket,tempfile
        from threading import Thread
        from approval_rollback_ipc import handle,assertion_request,submit
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.rollback_binding()
        key=Ed25519PrivateKey.generate()
        errors=[]
        with tempfile.TemporaryDirectory() as d,socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            path=d+"/sock"
            listener.bind(path)
            listener.listen()
            listener.settimeout(5)
            def worker():
                for _ in range(3):
                    try:
                        conn,_=listener.accept()
                        with conn,closing(sqlite3.connect(self.h.path)) as db:
                            handle(conn,db,self.f.policy,key.private_bytes_raw(),os.geteuid(),protected=True)
                    except Exception as e: errors.append(e)
            thread=Thread(target=worker,daemon=True)
            thread.start()
            args=(path,os.geteuid(),"alice",self.binding["request_id"],self.binding["fingerprint"])
            self.f.opts=assertion_request(*args)
            self.assertEqual(assertion_request(*args,challenge=self.f.opts["challenge"],response=self.f.assertion())["status"],"approved")
            auth,_=submit(*args,key.public_key().public_bytes_raw(),"/tmp/isolated","a"*40,"b"*40,protected=True)
            self.assertEqual(auth["nonce"],self.binding["request_id"])
            thread.join(6)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors,[])
    def test_rollback_wrong_peer(self):
        import os,socket
        from approval_rollback_ipc import authenticate
        with socket.socketpair()[0] as a:
            with self.assertRaises(PermissionError): authenticate(a,os.geteuid()+1)

    def protected_fixture_approve(self):
        import approval_webauthn
        with closing(sqlite3.connect(self.h.path)) as db:
            args=(db,self.f.policy,"alice",self.binding["request_id"],self.binding["fingerprint"])
            self.f.opts=approval_webauthn.options(*args)
            self.assertEqual(approval_webauthn.complete(*args,self.f.opts["challenge"],self.f.assertion())["status"],"approved")
    def test_rollback_gateway_fails_closed(self):
        self.rollback_binding()
        self.assertEqual(self.h.call("options",self.binding)[0],403)
        self.assertEqual(self.h.call("complete",dict(self.binding,challenge="x"*43,response={}))[0],403)
        with closing(sqlite3.connect(self.h.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recorded_approvals").fetchone(),(0,))

    def test_transaction_substitution_no_delivery(self):
        import os,socket,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from contextlib import contextmanager
        from approval_rollback_service import protected_database,ProtectedConnection
        from approval_rollback_ipc import serve,send
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.rollback_binding()
        self.protected_fixture_approve()
        for phase,attack in __import__("itertools").product(("before","after","delivery"),("hardlink","sidecar","ledger")):
            with self.subTest(phase=phase,attack=attack), tempfile.TemporaryDirectory(dir=Path.cwd()) as d:
                state=Path(d)
                ledger=state/"approvals.sqlite"
                with closing(sqlite3.connect(self.h.path)) as source,closing(sqlite3.connect(ledger)) as target:
                    source.backup(target)
                ledger.chmod(0o600)
                moved=state/"moved"
                def substitute():
                    if attack=="hardlink": os.link(ledger,state/"alias")
                    elif attack=="sidecar": (state/"approvals.sqlite-wal").symlink_to(ledger)
                    else:
                        moved.mkdir(mode=0o700)
                        ledger.rename(moved/"approvals.sqlite")
                        ledger.write_bytes(b"replacement")
                        ledger.chmod(0o600)
                original=ProtectedConnection.commit
                def commit(db):
                    if phase=="before": substitute()
                    original(db)
                    if phase=="after": substitute()
                owner=os.geteuid()
                @contextmanager
                def factory():
                    with protected_database(state,owner) as db:
                        yield db
                        if phase=="delivery": substitute()
                key=Ed25519PrivateKey.generate()
                a,b=socket.socketpair()
                with a,b:
                    send(a,dict(self.binding,operator="alice",op="issue"))
                    from unittest.mock import Mock
                    listener=Mock()
                    listener.accept.side_effect=[(b,None),StopIteration()]
                    with patch("approval_rollback_ipc.os.geteuid",return_value=os.geteuid()+1),patch("approval_rollback_ipc.authenticate"),patch.object(ProtectedConnection,"commit",commit):
                        # Keep filesystem checks tied to the actual fixture owner.
                        with self.assertRaises(StopIteration):
                            serve(listener,None,self.f.policy,key.private_bytes_raw(),os.getuid(),connection_factory=factory)
                    a.settimeout(2)
                    self.assertEqual(a.recv(4096),b"")
                if attack=="hardlink": (state/"alias").unlink()
                elif attack=="sidecar": (state/"approvals.sqlite-wal").unlink()
                else:
                    ledger.unlink()
                    (moved/"approvals.sqlite").rename(ledger)
                with closing(sqlite3.connect(ledger)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM execution_claims").fetchone(),(0 if phase=="before" else 1,))

    def test_protected_rollback_request_outcome_ipc(self):
        import os,socket,tempfile
        from threading import Thread
        from approval_rollback_ipc import handle,protected_call,assertion_request,submit
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.f.policy["allowed_actions"].append("rollback_version")
        key=Ed25519PrivateKey.generate()
        errors=[]
        with tempfile.TemporaryDirectory() as d,socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            path=d+"/sock"
            listener.bind(path)
            listener.listen()
            listener.settimeout(5)
            def worker():
                for _ in range(6):
                    try:
                        conn,_=listener.accept()
                        with conn,closing(sqlite3.connect(self.h.path)) as db:
                            handle(conn,db,self.f.policy,key.private_bytes_raw(),os.geteuid(),protected=True)
                    except Exception as e: errors.append(e)
            thread=Thread(target=worker,daemon=True)
            thread.start()
            peer=(path,os.geteuid())
            binding=protected_call(*peer,dict(op="request",operator="alice",root="/tmp/isolated",source="a"*40,target="b"*40))
            base=dict(operator="alice",**binding)
            self.assertEqual(protected_call(*peer,dict(op="inspect",**base))["parameters"]["commit_sha"],"b"*40)
            args=(*peer,"alice",binding["request_id"],binding["fingerprint"])
            self.f.opts=assertion_request(*args)
            assertion_request(*args,challenge=self.f.opts["challenge"],response=self.f.assertion())
            submit(*args,key.public_key().public_bytes_raw(),"/tmp/isolated","a"*40,"b"*40,protected=True)
            self.assertEqual(protected_call(*peer,dict(op="outcome",outcome="succeeded",**base)),{"status":"recorded"})
            thread.join(6)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors,[])
            with closing(sqlite3.connect(self.h.path)) as db:
                self.assertEqual(db.execute("SELECT event FROM execution_audit WHERE request_id=? ORDER BY event_id",(binding["request_id"],)).fetchall(),[("claimed",),("succeeded",)])
