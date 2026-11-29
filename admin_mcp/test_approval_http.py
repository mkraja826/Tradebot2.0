"""Signed Access JWT and real WebAuthn HTTP integration tests."""
import io,json,time,sqlite3,tempfile,unittest
from pathlib import Path
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
import test_approval_crypto
import approval_web
from approval_webauthn import encode

class HttpTests(unittest.TestCase):
    def setUp(self):
        fixture=test_approval_crypto.CryptoTests("test_valid")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.f=fixture
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=str(Path(self.tmp.name)/"test.sqlite")
        with sqlite3.connect(self.path) as db: fixture.db.backup(db)
        self.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        jwk=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        jwk.update(kid="test",alg="RS256")
        self.issuer="https://test.cloudflareaccess.com"
        self.aud="isolated-test"
        fixture.policy["operators"].append("bob")
        self.app=approval_web.application(lambda:sqlite3.connect(self.path),fixture.policy,{"issuer":self.issuer,"audience":self.aud,"allowed_subjects":["alice","bob"]},{"keys":[jwk]})
    def token(self,**overrides):
        now=int(time.time())
        claims=dict(iss=self.issuer,aud=self.aud,sub="alice",iat=now,exp=now+120)
        claims.update(overrides)
        return jwt.encode(claims,self.key,algorithm="RS256",headers={"kid":"test"})
    def call(self,route="review",body=None,token=True,**env):
        raw=json.dumps({"request_id":self.f.rid} if body is None else body).encode()
        e={"REMOTE_ADDR":"127.0.0.1","HTTP_HOST":"tradingbot.micirql.com","HTTP_ORIGIN":"https://tradingbot.micirql.com","REQUEST_METHOD":"POST","PATH_INFO":"/admin/approve/"+route,"CONTENT_TYPE":"application/json","CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw)}
        if token is not False: e["HTTP_CF_ACCESS_JWT_ASSERTION"]=self.token() if token is True else token
        e.update(env)
        status=[]
        out=b"".join(self.app(e,lambda s,h:status.append((s,dict(h)))))
        return int(status[0][0].split()[0]),json.loads(out),status[0][1]
    def test_review(self):
        s,b,h=self.call()
        self.assertEqual(s,200)
        self.assertEqual(b["fingerprint"],self.f.fp)
        self.assertEqual(h["Cache-Control"],"no-store")
    def test_missing(self): self.assertEqual(self.call(token=False)[0],403)
    def test_wrong_subject(self): self.assertEqual(self.call(token=self.token(sub="mallory"))[0],403)
    def test_wrong_owner(self): self.assertEqual(self.call(token=self.token(sub="bob"))[0],403)
    def test_wrong_audience(self): self.assertEqual(self.call(token=self.token(aud="wrong"))[0],403)
    def test_wrong_issuer(self): self.assertEqual(self.call(token=self.token(iss="https://other.cloudflareaccess.com"))[0],403)
    def test_expired(self): self.assertEqual(self.call(token=self.token(exp=1))[0],403)
    def test_forged_signature(self):
        t=self.token().split(".")
        t[2]=("A" if t[2][0]!="A" else "B")+t[2][1:]
        self.assertEqual(self.call(token=".".join(t))[0],403)
    def test_spoof_context(self): self.assertEqual(self.call(token=False,**{"recover.access_subject":"alice"})[0],403)
    def test_nonloopback(self): self.assertEqual(self.call(REMOTE_ADDR="192.0.2.1")[0],403)
    def test_cross_origin(self): self.assertEqual(self.call(HTTP_ORIGIN="https://example.com")[0],403)
    def test_wrong_host(self): self.assertEqual(self.call(HTTP_HOST="example.com")[0],403)
    def test_operator_in_body(self): self.assertEqual(self.call(body={"request_id":self.f.rid,"operator":"alice"})[0],403)
    def test_no_executor(self): self.assertEqual(self.call(route="execute")[0],404)
    def test_real_approval(self):
        binding={"request_id":self.f.rid,"fingerprint":self.f.fp}
        s,opts,_=self.call("options",binding)
        self.assertEqual(s,200)
        self.f.opts=opts
        body=dict(binding,challenge=opts["challenge"],response=self.f.assertion())
        s,b,_=self.call("complete",body)
        self.assertEqual(s,200)
        self.assertEqual(b["status"],"approved")
        self.assertEqual(self.call("complete",body)[0],403)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM recorded_approvals").fetchone()[0],1)
