import unittest
import tempfile
import subprocess
import ssl
import socket
import threading
import time
import hashlib
from pathlib import Path
from approval_remote_transport import server_context,client_context,identity,pins,read

class TLSIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root=Path(cls.tmp.name)
        def run(*args):
            subprocess.run(["openssl",*args],cwd=cls.root,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        run("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-addext","basicConstraints=critical,CA:TRUE","-addext","keyUsage=critical,keyCertSign,cRLSign","-subj","/CN=Test CA","-keyout","ca.key","-out","ca.pem")
        for name in ("server","client","bootstrap"):
            run("req","-newkey","rsa:2048","-nodes","-subj","/CN="+("localhost" if name=="server" else name),"-keyout",name+".key","-out",name+".csr")
            (cls.root/"ext").write_text("subjectAltName=DNS:localhost\nextendedKeyUsage=serverAuth\nkeyUsage=critical,digitalSignature\nbasicConstraints=critical,CA:FALSE\n" if name=="server" else "extendedKeyUsage=clientAuth\nkeyUsage=critical,digitalSignature\nbasicConstraints=critical,CA:FALSE\n")
            run("x509","-req","-in",name+".csr","-CA","ca.pem","-CAkey","ca.key","-CAcreateserial","-days","1","-extfile","ext","-out",name+".pem")
    def exchange(self,client,hostname):
        p=self.root
        server=server_context(str(p/"ca.pem"),str(p/"server.pem"),str(p/"server.key"))
        errors=[]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            listener.settimeout(5)
            def worker():
                try:
                    raw,_=listener.accept()
                    with raw:
                        raw.settimeout(5)
                        with server.wrap_socket(raw,server_side=True) as sock:
                            sock.sendall(b"ok")
                except Exception as exc: errors.append(exc)
            t=threading.Thread(target=worker)
            t.start()
            try:
                with socket.create_connection(listener.getsockname(),timeout=5) as raw:
                    with client.wrap_socket(raw,server_hostname=hostname) as sock:
                        self.assertEqual(sock.version(),"TLSv1.3")
                        self.assertEqual(sock.recv(2),b"ok")
                        self.assertEqual(identity(sock),hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/"server.pem").read_text())).hexdigest())
            finally: t.join(6)
        self.assertFalse(errors)
    def client(self):
        p=self.root
        return client_context(str(p/"ca.pem"),str(p/"client.pem"),str(p/"client.key"))
    def test_real_mutual_tls(self):
        self.exchange(self.client(),"localhost")
    def test_wrong_hostname(self):
        with self.assertRaises(ssl.SSLError): self.exchange(self.client(),"wrong.invalid")
    def test_missing_client_certificate(self):
        ctx=ssl.create_default_context(cafile=str(self.root/"ca.pem"))
        with self.assertRaises(ssl.SSLError): self.exchange(ctx,"localhost")
    def test_rotation_pins(self):
        self.assertEqual(pins(["a"*64,"b"*64]),{"a"*64,"b"*64})
        with self.assertRaises(ValueError): pins(["a"*64]*2)
    def test_expired_deadline(self):
        a,b=socket.socketpair()
        with a,b:
            b.sendall(b"{}\n")
            with self.assertRaises(TimeoutError): read(a,time.monotonic()-1)

    def test_checkpoint_roundtrip(self):
        import sqlite3
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_remote_transport import handle,request
        from approval_remote_retention import DOMAIN
        from approval_audit_chain import canonical
        p=self.root
        def pin(name):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/(name+".pem")).read_text())).hexdigest()
        signer=Ed25519PrivateKey.generate()
        remote=Ed25519PrivateKey.generate()
        cp={"archive_id":"isolated","count":1,"head":"a"*64}
        obj={"op":"bootstrap","checkpoint":cp,"nonce":"b"*64,"signature":signer.sign(DOMAIN+canonical(cp)).hex(),"extension":""}
        ctx=server_context(str(p/"ca.pem"),str(p/"server.pem"),str(p/"server.key"))
        config=dict(writer=pin("client"),bootstrapper=pin("bootstrap"),archive_id="isolated",signer_key=signer.public_key().public_bytes_raw(),receipt_key=remote.private_bytes_raw())
        errors=[]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            listener.settimeout(5)
            def worker():
                try:
                    with sqlite3.connect(":memory:") as db:
                        for _ in range(2):
                            raw,_=listener.accept()
                            with raw: handle(raw,ctx,db,**config)
                except Exception as exc: errors.append(exc)
            t=threading.Thread(target=worker)
            t.start()
            try:
                boot=client_context(str(p/"ca.pem"),str(p/"bootstrap.pem"),str(p/"bootstrap.key"))
                args=(pin("server"),obj,remote.public_key().public_bytes_raw(),"isolated")
                self.assertEqual(request("localhost",listener.getsockname()[1],boot,*args)["checkpoint"],cp)
                self.assertEqual(request("localhost",listener.getsockname()[1],self.client(),pin("server"),{"op":"latest","nonce":"c"*64},remote.public_key().public_bytes_raw(),"isolated")["checkpoint"],cp)
            finally: t.join(12)
        self.assertFalse(errors)

    def test_checkpoint_bootstrap_only(self):
        import sqlite3
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_remote_transport import handle,request
        from approval_remote_retention import DOMAIN
        from approval_audit_chain import canonical
        p=self.root
        signer=Ed25519PrivateKey.generate()
        receipt=Ed25519PrivateKey.generate()
        def pin(name):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/(name+".pem")).read_text())).hexdigest()
        config=dict(writer="a"*64,bootstrapper=pin("client"),archive_id="isolated",signer_key=signer.public_key().public_bytes_raw(),receipt_key=receipt.private_bytes_raw())
        cp={"archive_id":"isolated","count":1,"head":"b"*64}
        obj=dict(op="bootstrap",nonce="c"*64,checkpoint=cp,signature=signer.sign(DOMAIN+canonical(cp)).hex(),extension="")
        ctx=server_context(str(p/"ca.pem"),str(p/"server.pem"),str(p/"server.key"))
        errors=[]
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            listener.settimeout(5)
            def worker():
                try:
                    raw,_=listener.accept()
                    with raw,sqlite3.connect(":memory:") as db:
                        handle(raw,ctx,db,**config)
                        assert db.execute("SELECT count FROM remote_checkpoints").fetchone()==(1,)
                except Exception as exc: errors.append(exc)
            t=threading.Thread(target=worker)
            t.start()
            try:
                result=request("localhost",listener.getsockname()[1],self.client(),pin("server"),obj,receipt.public_key().public_bytes_raw(),"isolated")
                self.assertEqual(result["checkpoint"],cp)
            finally: t.join(6)
        self.assertFalse(errors)
    def test_revoked_writer(self):
        from approval_remote_transport import dispatch
        with self.assertRaises(PermissionError):
            dispatch(None,"a"*64,"a"*64,"b"*64,"isolated",b"",b"",{"op":"latest","nonce":"c"*64},revoked=["a"*64])

    def test_service_restart_preserves_checkpoint(self):
        import sqlite3
        from approval_remote_service import serve
        from approval_remote_transport import request
        from approval_remote_retention import DOMAIN
        from approval_audit_chain import canonical
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        p=self.root
        def pin(name):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/(name+".pem")).read_text())).hexdigest()
        signer=Ed25519PrivateKey.generate()
        remote=Ed25519PrivateKey.generate()
        config=dict(writer=pin("client"),bootstrapper=pin("bootstrap"),archive_id="isolated",signer_key=signer.public_key().public_bytes_raw(),receipt_key=remote.private_bytes_raw())
        cp={"archive_id":"isolated","count":1,"head":"a"*64}
        boot=client_context(str(p/"ca.pem"),str(p/"bootstrap.pem"),str(p/"bootstrap.key"))
        with tempfile.TemporaryDirectory() as d:
            dbpath=Path(d)/"retention.sqlite"
            sqlite3.connect(dbpath).close()
            uri=dbpath.as_uri()+"?mode=rw"
            for client,obj in [(boot,dict(op="bootstrap",checkpoint=cp,nonce="b"*64,signature=signer.sign(DOMAIN+canonical(cp)).hex(),extension="")),(self.client(),dict(op="latest",nonce="c"*64))]:
                stop=threading.Event()
                ctx=server_context(str(p/"ca.pem"),str(p/"server.pem"),str(p/"server.key"))
                with socket.socket() as listener:
                    listener.bind(("127.0.0.1",0))
                    listener.listen()
                    t=threading.Thread(target=serve,args=(listener,ctx,uri,config,stop.is_set))
                    t.start()
                    try:
                        self.assertEqual(request("localhost",listener.getsockname()[1],client,pin("server"),obj,remote.public_key().public_bytes_raw(),"isolated")["checkpoint"],cp)
                    finally:
                        stop.set()
                        t.join(7)
                    self.assertFalse(t.is_alive())

    def test_checkpoint_across_independent_processes(self):
        import sqlite3,sys,select,json
        from approval_remote_transport import request
        from approval_remote_retention import DOMAIN
        from approval_audit_chain import canonical
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        p=self.root
        def pin(name):
            return hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/(name+".pem")).read_text())).hexdigest()
        signer=Ed25519PrivateKey.generate()
        remote=Ed25519PrivateKey.generate()
        cp={"archive_id":"isolated","count":1,"head":"a"*64}
        boot=client_context(str(p/"ca.pem"),str(p/"bootstrap.pem"),str(p/"bootstrap.key"))
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"retention.sqlite"
            sqlite3.connect(db).close()
            config=dict(writer=pin("client"),bootstrapper=pin("bootstrap"),archive_id="isolated",signer_key=signer.public_key().public_bytes_raw().hex(),receipt_key=remote.private_bytes_raw().hex())
            cfg=Path(d)/"config.json"
            cfg.write_text(json.dumps(config))
            cfg.chmod(0o600)
            code="""import sys,json,socket
from pathlib import Path
from approval_remote_service import serve
from approval_remote_transport import server_context
p=Path(sys.argv[1])
cfg=json.loads(Path(sys.argv[2]).read_text())
for k in ('signer_key','receipt_key'): cfg[k]=bytes.fromhex(cfg[k])
ctx=server_context(str(p/'ca.pem'),str(p/'server.pem'),str(p/'server.key'))
with socket.socket() as s:
    s.bind(('127.0.0.1',0))
    s.listen()
    print(s.getsockname()[1],flush=True)
    serve(s,ctx,sys.argv[3],cfg,lambda:False)
"""
            for client,obj in [(boot,dict(op="bootstrap",checkpoint=cp,nonce="b"*64,signature=signer.sign(DOMAIN+canonical(cp)).hex(),extension="")),(self.client(),dict(op="latest",nonce="c"*64))]:
                proc=subprocess.Popen([sys.executable,"-c",code,str(p),str(cfg),db.as_uri()+"?mode=rw"],cwd=Path(__file__).parent,stdout=subprocess.PIPE,text=True)
                try:
                    self.assertTrue(select.select([proc.stdout],[],[],5)[0])
                    port=int(proc.stdout.readline())
                    self.assertEqual(request("localhost",port,client,pin("server"),obj,remote.public_key().public_bytes_raw(),"isolated")["checkpoint"],cp)
                finally:
                    proc.kill()
                    proc.wait(timeout=5)
                    proc.stdout.close()
