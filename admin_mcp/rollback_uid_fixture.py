"""CI only: ephemeral keys and ledger, never live state."""
import os,sys,json,socket,sqlite3
from pathlib import Path
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_rollback_ipc import handle,submit,assertion_request,serve
from approval_rollback_service import protected_database
from webauthn.helpers.exceptions import InvalidAuthenticationResponse
from test_approval_e2e import EndToEndTests

mode,root,client,signer=sys.argv[1:]
root=Path(root)
client,signer=int(client),int(signer)
policy={"operators":["alice"],"allowed_actions":["rollback_version"]}
import approval_rollback_provision as provisioning
provisioning.STATE=root/"private"
provisioning.CONFIG=root/"config"
provisioning.SIGNER_ACCOUNT="rt-rollback-test"
if mode=="unsafe-policy":
    assert os.geteuid()==signer
    def snapshot():
        with protected_database(root/"private",signer) as db:
            return tuple(db.iterdump())
    before=snapshot()
    for operation in (lambda: provisioning.provision("alice"),lambda: provisioning.provision_intent("alice","a"*40,"b"*40,"/tmp/isolated")):
        try: operation()
        except OSError as exc:
            import errno
            assert exc.errno in (None,errno.EACCES,errno.EPERM,errno.ELOOP,errno.ENOTDIR)
        else: raise AssertionError("unsafe policy accepted")
        assert snapshot()==before
    with protected_database(root/"private",signer) as db:
        assert db.execute("SELECT count(*) FROM credentials").fetchone()==(1,)
        assert db.execute("SELECT count(*) FROM enrollment_challenges").fetchone()==(0,)
    print("Unsafe policy rejected by both provisioning entrypoints")
elif mode=="server":
    assert os.geteuid()==signer!=client
    os.umask(0o077)
    f=EndToEndTests()
    f.setUp()
    try:
        f.rollback_binding()
        # Export only the ephemeral authenticator key to the CI client.
        from cryptography.hazmat.primitives import serialization
        (root/"run/authenticator").write_bytes(f.f.key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        os.chmod(root/"run/authenticator",0o640)
        policy.update(f.f.policy)
        with closing(sqlite3.connect(f.h.path)) as source,closing(sqlite3.connect(root/"private/approvals.sqlite")) as db:
            source.backup(db)
        # Replace the seeded credential with a real verified registration.
        import hashlib,struct,cbor2
        from enrollment_store import initialize_enrollment
        from approval_webauthn import encode
        with protected_database(root/"private",signer) as db:
            db.execute("DELETE FROM credentials")
            db.commit()
            initialize_enrollment(db)
        challenge=provisioning.provision("alice")
        cid=f.f.cid
        pub=f.f.key.public_key().public_numbers()
        cose=cbor2.dumps({1:2,3:-7,-1:1,-2:pub.x.to_bytes(32,"big"),-3:pub.y.to_bytes(32,"big")})
        auth=hashlib.sha256(policy["rp_id"].encode()).digest()+bytes([0x45])+struct.pack(">I",0)+bytes(16)+struct.pack(">H",len(cid))+cid+cose
        data=json.dumps({"type":"webauthn.create","challenge":encode(challenge),"origin":policy["origin"],"crossOrigin":False}).encode()
        response=json.dumps({"id":encode(cid),"rawId":encode(cid),"type":"public-key","response":{"clientDataJSON":encode(data),"attestationObject":encode(cbor2.dumps({"fmt":"none","attStmt":{},"authData":auth}))}})
        assert provisioning.provision("alice",challenge,response)==cid
        try: provisioning.provision("alice",challenge,response)
        except ValueError: pass
        else: raise AssertionError("registration replay accepted")
        with protected_database(root/"private",signer) as db:
            assert db.execute("SELECT count(*) FROM credentials").fetchone()==(1,)
        review=provisioning.provision_intent("alice","a"*40,"b"*40,"/tmp/isolated")
        f.binding={"request_id":review["intent"]["request_id"],"fingerprint":review["fingerprint"]}
        key=Ed25519PrivateKey.generate()
        (root/"private/key").write_bytes(key.private_bytes_raw())
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(root/"run/sock"))
            os.chmod(root/"run/sock",0o660)
            s.listen()
            s.settimeout(None)
            (root/"run/binding").write_text(json.dumps([f.binding,key.public_key().public_bytes_raw().hex()]))
            os.chmod(root/"run/binding",0o644)
            # Exercise the actual production accept loop in a child with the same signer UID.
            pid=os.fork()
            if pid==0:
                try: serve(s,(root/"private/approvals.sqlite").as_uri()+"?mode=rw",policy,key.private_bytes_raw(),client,connection_factory=lambda: protected_database(root/"private",signer))
                finally: os._exit(1)
            try:
                import time
                deadline=time.monotonic()+45
                while not (root/"run/finished").exists():
                    if os.waitpid(pid,os.WNOHANG)[0]: raise RuntimeError("signer exited")
                    if time.monotonic()>deadline: raise TimeoutError("fixture deadline")
                    time.sleep(.1)
            finally:
                import signal
                try: os.kill(pid,signal.SIGTERM)
                except ProcessLookupError: pass
                try: os.waitpid(pid,0)
                except ChildProcessError: pass
            with closing(sqlite3.connect(root/"private/approvals.sqlite")) as db:
                assert db.execute("SELECT count(*) FROM execution_claims").fetchone()==(1,)
    finally: f.doCleanups()
else:
    for operation in (lambda: provisioning.provision("alice"),lambda: provisioning.provision_intent("alice","a"*40,"b"*40,"/tmp/isolated")):
        try: operation()
        except PermissionError: pass
        else: raise AssertionError("unauthorized provisioning")
    binding,pub=json.loads((root/"run/binding").read_text())
    assert not os.access(root/"private/approvals.sqlite",os.R_OK) and not os.access(root/"private/approvals.sqlite",os.W_OK)
    assert not os.access(root/"private/key",os.R_OK) and not os.access(root/"private/key",os.W_OK)
    args=(str(root/"run/sock"),signer,"alice",binding["request_id"],binding["fingerprint"],bytes.fromhex(pub),"/tmp/isolated","a"*40,"b"*40)
    if mode=="client":
        assert os.geteuid()==client
        from test_approval_crypto import CryptoTests
        from cryptography.hazmat.primitives.serialization import load_pem_private_key
        f=CryptoTests()
        f.key=load_pem_private_key((root/"run/authenticator").read_bytes(),password=None)
        f.policy={"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com"}
        for raw in (b"{\n",b'{"op":"options","op":"issue"}\n',b"[]\n",b"{}\n"):
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(5)
                sock.connect(args[0])
                sock.sendall(raw)
                try: assert sock.recv(1)==b""
                except ConnectionResetError: pass
        f.opts=assertion_request(*args[:5])
        import base64
        cid=f.opts["allowCredentials"][0]["id"]
        f.cid=base64.urlsafe_b64decode(cid+"="*(-len(cid)%4))
        def denied_assertion(response):
            try: assertion_request(*args[:5],challenge=f.opts["challenge"],response=response)
            except (OSError,ValueError): pass
            else: raise AssertionError("invalid or replayed assertion accepted")
        denied_assertion(f.assertion(bad=True))
        response=f.assertion()
        assert assertion_request(*args[:5],challenge=f.opts["challenge"],response=response)["status"]=="approved"
        denied_assertion(response)
        auth,_=submit(*args,protected=True)
        assert auth["nonce"]==binding["request_id"]
    else:
        try: submit(*args,protected=True)
        except (OSError,ValueError): pass
        else: raise AssertionError("unauthorized signing")
