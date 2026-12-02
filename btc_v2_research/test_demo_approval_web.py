"""Real JWT and WebAuthn signatures against the production WSGI application."""
import copy
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from btc_v2_research import demo_activation as a
from btc_v2_research import demo_approval_web as web
from btc_v2_research import test_demo_activation as fixtures


class ApprovalWebTests(unittest.TestCase):
    def setUp(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        self.now=int(time.time());self.fixture=fixtures.PasskeyTests();self.fixture.setUp()
        self.request=a.review_request(revision="a"*40,account="11",evidence={k:"b"*64 for k in a.GATES},now=self.now)
        self.fixture.request=self.request;self.record=self.fixture.record;self.record["operator"]="test-operator"
        self.review=dict(request=self.request,challenge=a.b64(a.challenge(self.request)))
        self.config=dict(revision="a"*40,account="11",rp_id=a.RP_ID,origin=a.ORIGIN,
            access=dict(issuer="https://test.cloudflareaccess.com",audience="test-audience",allowed_subjects=["test-operator"]))
        self.private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        jwk=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.private.public_key()));jwk.update(kid="test-key",alg="RS256",use="sig")
        self.keys=jwt.PyJWKSet.from_dict(dict(keys=[jwk]));self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        def document(path):return self.review if path==web.REVIEW else dict(credentials=[self.record])
        self.app=web.application(self.config,documents=document,spool=self.directory.name,keys=lambda:self.keys,clock=lambda:self.now)

    def token(self,**changes):
        import jwt
        claims=dict(iss=self.config["access"]["issuer"],aud="test-audience",sub="test-operator",iat=self.now,exp=self.now+300)
        claims.update(changes)
        return jwt.encode(claims,self.private,algorithm="RS256",headers=dict(kid="test-key"))

    def call(self,path="/review",body=None,**changes):
        raw=json.dumps(body if body is not None else dict(fingerprint=a.digest(self.request))).encode()
        env=dict(REMOTE_ADDR="127.0.0.1",HTTP_HOST=a.RP_ID,HTTP_CF_ACCESS_JWT_ASSERTION=self.token(),
            PATH_INFO=web.BASE+path,REQUEST_METHOD="POST",HTTP_ORIGIN=a.ORIGIN,CONTENT_TYPE="application/json",CONTENT_LENGTH=str(len(raw)))
        env["wsgi.input"]=io.BytesIO(raw);env.update(changes);response=[]
        result=b"".join(self.app(env,lambda status,headers:response.append((status,dict(headers)))))
        return response[0][0],response[0][1],result

    def test_review_requires_signed_identity_and_returns_exact_scope(self):
        status,headers,raw=self.call();self.assertEqual(status,"200 OK");review=json.loads(raw)
        self.assertEqual(review["request"],self.request);self.assertFalse(review["transmission_enabled"])
        self.assertEqual(review["user_verification"],"required");self.assertEqual(headers["Cache-Control"],"no-store")
        self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        self.assertEqual(self.call(HTTP_CF_ACCESS_JWT_ASSERTION="")[0],"403 Forbidden")
        for changes in [dict(aud="other"),dict(sub="other"),dict(exp=self.now-1),dict(iss="https://other.cloudflareaccess.com")]:
            self.assertEqual(self.call(HTTP_CF_ACCESS_JWT_ASSERTION=self.token(**changes))[0],"403 Forbidden")

    def test_origin_host_peer_and_spoofed_subject_cannot_bypass_access(self):
        for changes in [dict(HTTP_ORIGIN="https://evil.example"),dict(HTTP_HOST="evil.example"),dict(REMOTE_ADDR="192.0.2.1"),
                        dict(HTTP_CF_ACCESS_JWT_ASSERTION="",**{"recover.access_subject":"test-operator"})]:
            self.assertEqual(self.call(**changes)[0],"403 Forbidden")

    def test_fingerprint_tamper_expiry_and_wrong_operator_passkey_deny(self):
        self.assertEqual(self.call(body=dict(fingerprint="c"*64))[0],"403 Forbidden")
        self.now+=301;self.assertEqual(self.call()[0],"403 Forbidden");self.now-=301
        self.record["operator"]="other";self.assertEqual(self.call()[0],"403 Forbidden")

    def test_static_assets_also_require_access(self):
        self.assertEqual(self.call(path="",REQUEST_METHOD="GET")[0],"200 OK")
        self.assertEqual(self.call(path="",REQUEST_METHOD="GET",HTTP_CF_ACCESS_JWT_ASSERTION="")[0],"403 Forbidden")
        self.assertEqual(self.call(path="/page.js",REQUEST_METHOD="GET")[0],"200 OK")
        self.assertEqual(self.call(path="/activate")[0],"404 Not Found")

    @unittest.skipUnless(os.name=="posix","production spool uses Linux no-follow and directory fsync")
    def test_valid_passkey_spools_once_without_creating_grant(self):
        assertion=self.fixture.assertion();body=dict(fingerprint=a.digest(self.request),assertion=assertion)
        status,_,raw=self.call(path="/complete",body=body);self.assertEqual(status,"200 OK")
        receipt=json.loads(raw);self.assertFalse(receipt["transmission_enabled"])
        self.assertEqual(receipt["activation"],"root_verification_pending")
        path=Path(self.directory.name)/(self.request["nonce"]+".json")
        self.assertEqual(json.loads(path.read_text())["assertion"],assertion)
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        self.assertEqual(self.call(path="/complete",body=body)[0],"409 Conflict")
        self.assertEqual(len(list(Path(self.directory.name).iterdir())),1)

    def test_invalid_passkey_never_spools(self):
        for assertion in [self.fixture.assertion(flags=1),self.fixture.assertion(origin="https://evil.example"),
                          self.fixture.assertion(challenge=b"wrong")]:
            status,_,_=self.call(path="/complete",body=dict(fingerprint=a.digest(self.request),assertion=assertion))
            self.assertEqual(status,"403 Forbidden")
        self.assertFalse(list(Path(self.directory.name).iterdir()))

    def test_ambiguous_json_and_oversized_body_deny(self):
        raw=b'{"fingerprint":"a","fingerprint":"b"}'
        self.assertEqual(self.call(**{"wsgi.input":io.BytesIO(raw),"CONTENT_LENGTH":str(len(raw))})[0],"403 Forbidden")
        self.assertEqual(self.call(CONTENT_LENGTH="65537")[0],"403 Forbidden")

    def test_revocation_and_expiry_apply_to_same_autonomous_grant(self):
        grant=dict(request=self.request,assertion=self.fixture.assertion(),credential_id=self.record["id"],
                   counter_before=0,counter_after=1,approved_at=self.now)
        provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:self.now)
        from btc_v2_research.demo_account_binding import Binding
        snapshot=dict(binding=Binding("11","22","33"),sizing=dict(leverage=20,allocation="0.20",settlement="USD",quantity=10,entry_sizing_verified=True),
            identity=dict(account_identity_verified=True,parent_membership_verified=True,gold_main_isolation_verified=True))
        def document(path):return grant if path==a.GRANT else dict(credentials=[self.record])
        with patch.object(a,"secure_document",side_effect=document):
            for event in ("trade-1","trade-2","after-restart"):
                # One valid scope grant authorizes distinct independently bound
                # transactions; no per-trade assertion or manual prompt exists.
                provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:self.now)
                payload=dict(account="11",product_id=84,action="entry",event=event,fields={"size":10},entry_allocation="0.20")
                self.assertTrue(provider("entry",snapshot,dict(payload=payload,fingerprint=a.digest(payload))))
            self.record["enabled"]=False;self.assertFalse(provider.active());self.record["enabled"]=True
            self.now=self.request["execution_expires_at"];self.assertFalse(provider.active())

    def test_one_passkey_grant_drives_distinct_simulated_operations_and_prevents_duplicate_after_restart(self):
        from btc_v2_research import test_demo_engine as engine_fixtures
        from btc_v2_research.demo_recovery_journal import RecoveryJournal
        fixture=engine_fixtures.EngineTests();fixture.setUp()
        try:
            fixture.now=self.now
            # This is a simulated venue with fake account IDs. Match its
            # synthetic UI observation to the same clock as the JWT/passkey
            # fixture, without mutating shared fixtures or production evidence.
            fixture.engine.evidence=copy.deepcopy(fixture.engine.evidence)
            fixture.engine.evidence['observed_utc']=datetime.fromtimestamp(self.now-100,timezone.utc).isoformat()
            fixture.adopt()
            grant=dict(request=self.request,assertion=self.fixture.assertion(),credential_id=self.record["id"],
                       counter_before=0,counter_after=1,approved_at=self.now)
            provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:fixture.now)
            fixture.engine.authorize=provider
            def document(path):return grant if path==a.GRANT else dict(credentials=[self.record])
            with patch.object(a,"secure_document",side_effect=document):
                self.assertEqual(fixture.engine.execute(fixture.snapshot(),event="scoped-tp",action="protect",side="buy",size=33,
                    kind="take_profit_order",trigger="58000")["status"],"confirmed")
                self.assertEqual(fixture.engine.execute(fixture.snapshot(),event="scoped-amend",action="amend",order_id=10,
                    trigger="60500")["status"],"confirmed")
                self.assertEqual(len(fixture.venue.calls),2)
                fixture.journal.close();fixture.journal=RecoveryJournal(fixture.directory.name,"11");fixture.engine.journal=fixture.journal
                fixture.engine.execute(fixture.snapshot(),event="scoped-amend",action="amend",order_id=10,trigger="60500")
                self.assertEqual(len(fixture.venue.calls),2)
                self.record["enabled"]=False
                result=fixture.engine.execute(fixture.snapshot(),event="revoked-amend",action="amend",order_id=10,trigger="60400")
                self.assertEqual(result["status"],"disabled");self.assertEqual(len(fixture.venue.calls),2)
        finally:fixture.doCleanups()
