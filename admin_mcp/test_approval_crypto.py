"""Real ES256 assertion verification using ephemeral software credentials."""
import hashlib
import json
import struct
import unittest
import sqlite3
import cbor2
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes
import approval_intent as i
import approval_webauthn as w

class CryptoTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE credentials(id BLOB PRIMARY KEY,operator TEXT,public_key BLOB,sign_count INTEGER)")
        i.initialize(self.db)
        w.initialize(self.db)
        self.policy={"operators":["alice"],"allowed_actions":["deploy_version"],"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com"}
        self.key=ec.generate_private_key(ec.SECP256R1())
        p=self.key.public_key().public_numbers()
        cose=cbor2.dumps({1:2,3:-7,-1:1,-2:p.x.to_bytes(32,"big"),-3:p.y.to_bytes(32,"big")})
        self.cid=b"isolated-test-credential"
        self.db.execute("INSERT INTO credentials VALUES (?,?,?,?)",(self.cid,"alice",cose,0))
        self.db.commit()
        self.rid,self.fp=i.create(self.db,self.policy,"alice","deploy_version",{"commit_sha":"a"*40})
        self.opts=w.options(self.db,self.policy,"alice",self.rid,self.fp)

    def assertion(self,origin=None,rp=None,flags=5,challenge=None,bad=False,count=1):
        client=json.dumps({"type":"webauthn.get","challenge":challenge or self.opts["challenge"],"origin":origin or self.policy["origin"],"crossOrigin":False},separators=(",",":")).encode()
        auth=hashlib.sha256((rp or self.policy["rp_id"]).encode()).digest()+bytes([flags])+struct.pack(">I",count)
        sig=self.key.sign(auth+hashlib.sha256(client).digest(),ec.ECDSA(hashes.SHA256()))
        if bad: sig=sig[:-1]+bytes([sig[-1]^1])
        return {"id":w.encode(self.cid),"rawId":w.encode(self.cid),"type":"public-key","response":{"clientDataJSON":w.encode(client),"authenticatorData":w.encode(auth),"signature":w.encode(sig),"userHandle":None}}

    def complete(self,**kwargs):
        return w.complete(self.db,self.policy,"alice",self.rid,self.fp,self.opts["challenge"],self.assertion(**kwargs))

    def reject(self,**kwargs):
        from webauthn.helpers.exceptions import InvalidAuthenticationResponse
        with self.assertRaises(InvalidAuthenticationResponse): self.complete(**kwargs)
        self.assertEqual(self.db.execute("SELECT count(*) FROM recorded_approvals").fetchone()[0],0)
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],0)

    def test_valid(self):
        self.assertEqual(self.complete()["status"],"approved")
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],1)

    def test_signature(self): self.reject(bad=True)
    def test_origin(self): self.reject(origin="https://example.com")
    def test_rp(self): self.reject(rp="example.com")
    def test_uv(self): self.reject(flags=1)
    def test_presence(self): self.reject(flags=4)
    def test_challenge(self): self.reject(challenge=w.encode(b"x"*32))
    def test_counter(self):
        self.db.execute("UPDATE credentials SET sign_count=2")
        self.db.commit()
        from webauthn.helpers.exceptions import InvalidAuthenticationResponse
        with self.assertRaises(InvalidAuthenticationResponse): self.complete(count=1)
        self.assertEqual(self.db.execute("SELECT sign_count FROM credentials").fetchone()[0],2)

if __name__=="__main__": unittest.main()
