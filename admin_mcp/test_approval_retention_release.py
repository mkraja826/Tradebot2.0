import unittest
import tempfile
import hashlib
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

class ReleaseTests(unittest.TestCase):
    def test_release_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"service.py"
            p.write_bytes(b"candidate")
            manifest={p.name:hashlib.sha256(b"candidate").hexdigest()}
            self.assertTrue(verify_release(d,manifest))
            p.write_bytes(b"modified")
            with self.assertRaises(ValueError): verify_release(d,manifest)
    def test_rollback_preserves_state(self):
        self.assertTrue(rollback_plan("a"*40,"b"*40,schema_compatible=True)["preserve_retention_database"])
        with self.assertRaises(ValueError): rollback_plan("a"*40,"b"*40,schema_compatible=False)

    def test_executable_install_and_rollback(self):
        import subprocess,sys,json,sqlite3,time
        from approval_rollback_authorization import DOMAIN as ROLLBACK_DOMAIN
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_signed_release import DOMAIN
        from approval_audit_chain import canonical
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            state=root/"retention.sqlite"
            with sqlite3.connect(state) as db:
                db.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO remote_checkpoints VALUES ('isolated',1,?)",("a"*64,))
            before=state.read_bytes()
            key=Ed25519PrivateKey.generate()
            (root/"pub").write_bytes(key.public_key().public_bytes_raw())
            (root/"trusted-release.sha256").write_text(hashlib.sha256((root/"pub").read_bytes()).hexdigest())
            rollback=Ed25519PrivateKey.generate()
            (root/"trusted-rollback.pub").write_bytes(rollback.public_key().public_bytes_raw())
            for name in ("trusted-release.sha256","trusted-rollback.pub"): (root/name).chmod(0o600)
            auth={"root":str(root),"from":"a"*40,"to":"b"*40,"nonce":"c"*64,"expires":int(time.time())+120}
            (root/"auth").write_text(json.dumps(auth))
            (root/"auth.sig").write_bytes(rollback.sign(ROLLBACK_DOMAIN+canonical(auth)))
            cli=[sys.executable,str(Path(__file__).with_name("approval_retention_install.py")),d]
            for commit in ("a"*40,"b"*40):
                release=root/"releases"/commit
                release.mkdir(parents=True)
                (release/"service.py").write_bytes(b"candidate")
                manifest={"commit":commit,"schema":1,"files":{"service.py":hashlib.sha256(b"candidate").hexdigest()}}
                (root/"manifest").write_text(json.dumps(manifest))
                (root/"sig").write_bytes(key.sign(DOMAIN+canonical(manifest)))
                args=cli+[commit,str(root/"manifest"),"--signature",str(root/"sig"),"--public-key",str(root/"pub")]
                if commit=="b"*40: args+=["--rollback-from","a"*40,"--authorization",str(root/"auth"),"--authorization-signature",str(root/"auth.sig")]
                if commit=="a"*40:
                    (root/".active-next").symlink_to("releases/"+"f"*40)
                    procs=[subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) for _ in range(2)]
                    try:
                        self.assertEqual(sorted(p.wait(timeout=10) for p in procs),[0,1])
                    finally:
                        for p in procs:
                            if p.poll() is None: p.kill(); p.wait()
                else: subprocess.run(args,check=True)
            self.assertEqual((root/"active").resolve(),root/"releases"/("b"*40))
            self.assertEqual(state.read_bytes(),before)
            with sqlite3.connect(state) as db: db.execute("PRAGMA user_version=2")
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)

    def test_actual_process_lifecycle(self):
        import subprocess,sys
        code="import socket,signal; from approval_remote_service import serve; stop=[False]; signal.signal(signal.SIGTERM,lambda *a: stop.__setitem__(0,True)); s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); print('ready',flush=True); serve(s,None,None,{},lambda:stop[0]); s.close()"
        proc=subprocess.Popen([sys.executable,"-c",code],cwd=Path(__file__).parent,stdout=subprocess.PIPE,text=True)
        try:
            import select
            self.assertTrue(select.select([proc.stdout],[],[],5)[0])
            self.assertEqual(proc.stdout.readline().strip(),"ready")
            proc.terminate()
            self.assertEqual(proc.wait(timeout=5),0)
        finally:
            if proc.poll() is None: proc.kill(); proc.wait()
            proc.stdout.close()

    def test_wrong_release_pin(self):
        from approval_activation_guard import check_pin
        with self.assertRaises(PermissionError): check_pin(b"wrong","a"*64)
    def test_rollback_replay(self):
        import time
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_rollback_authorization import consume,DOMAIN
        from approval_audit_chain import canonical
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            key=Ed25519PrivateKey.generate()
            auth={"root":d,"from":"a"*40,"to":"b"*40,"nonce":"c"*64,"expires":int(time.time())+120}
            sig=key.sign(DOMAIN+canonical(auth))
            args=(root,"a"*40,"b"*40,auth,sig,key.public_key().public_bytes_raw())
            consume(*args)
            with self.assertRaises(FileExistsError): consume(*args)

    def test_protected_trust_permissions(self):
        from approval_activation_guard import protected_read
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p=root/"pin"
            p.write_bytes(b"test")
            p.chmod(0o644)
            with self.assertRaises(PermissionError): protected_read(root,"pin")
            p.chmod(0o600)
            self.assertEqual(protected_read(root,"pin"),b"test")
            (root/"link").symlink_to(p)
            with self.assertRaises(OSError): protected_read(root,"link")
    def test_crashed_lock_owner(self):
        import subprocess,sys,select
        from approval_activation_guard import activation_lock
        with tempfile.TemporaryDirectory() as d:
            code="import sys,time; from approval_activation_guard import activation_lock; lock=activation_lock(sys.argv[1]); lock.__enter__(); print('locked',flush=True); time.sleep(60)"
            p=subprocess.Popen([sys.executable,"-c",code,d],cwd=Path(__file__).parent,stdout=subprocess.PIPE,text=True)
            try:
                self.assertTrue(select.select([p.stdout],[],[],5)[0])
                self.assertEqual(p.stdout.readline().strip(),"locked")
            finally:
                p.kill(); p.wait(timeout=5); p.stdout.close()
            with activation_lock(d): pass

    def test_activation_crash_points(self):
        import subprocess,sys,sqlite3,json
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_signed_release import DOMAIN
        from approval_audit_chain import canonical
        from approval_retention_install import activate
        for phase in ("before","after"):
            with self.subTest(phase=phase),tempfile.TemporaryDirectory(dir="/tmp") as d:
                root=Path(d)
                (root/"ISOLATED_TEST_ONLY").touch()
                with sqlite3.connect(root/"retention.sqlite") as db:
                    db.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
                    db.execute("PRAGMA user_version=1")
                    db.execute("INSERT INTO remote_checkpoints VALUES ('isolated',1,?)",("a"*64,))
                before=(root/"retention.sqlite").read_bytes()
                commit="a"*40
                release=root/"releases"/commit
                release.mkdir(parents=True)
                (release/"service.py").write_bytes(b"candidate")
                key=Ed25519PrivateKey.generate()
                pub=key.public_key().public_bytes_raw()
                pin=root/"trusted-release.sha256"
                pin.write_text(hashlib.sha256(pub).hexdigest())
                pin.chmod(0o600)
                manifest={"commit":commit,"schema":1,"files":{"service.py":hashlib.sha256(b"candidate").hexdigest()}}
                sig=key.sign(DOMAIN+canonical(manifest))
                code="""import os,sys,json
from unittest.mock import patch
from approval_retention_install import activate
real=os.replace
def crash(src,dst):
    if sys.argv[1]=='after': real(src,dst)
    os._exit(77)
with patch('approval_retention_install.os.replace',side_effect=crash):
    activate(sys.argv[2],sys.argv[3],json.loads(sys.argv[4]),signature=bytes.fromhex(sys.argv[5]),public_key=bytes.fromhex(sys.argv[6]))
"""
                result=subprocess.run([sys.executable,"-c",code,phase,d,commit,json.dumps(manifest),sig.hex(),pub.hex()],cwd=Path(__file__).parent,timeout=10)
                self.assertEqual(result.returncode,77)
                if phase=="before":
                    self.assertFalse((root/"active").exists())
                    activate(root,commit,manifest,signature=sig,public_key=pub)
                else:
                    with self.assertRaises(ValueError):
                        activate(root,commit,manifest,signature=sig,public_key=pub)
                from approval_activation_reconcile import reconcile
                self.assertEqual(reconcile(root,commit,manifest,sig,pub),"verified_active")
                self.assertEqual(reconcile(root,"b"*40,manifest,sig,pub),"manual_review_required")
                self.assertEqual((root/"active").resolve(),release)
                self.assertEqual((root/"retention.sqlite").read_bytes(),before)
                (release/"service.py").write_bytes(b"tampered")
                with self.assertRaises(ValueError): reconcile(root,commit,manifest,sig,pub)
