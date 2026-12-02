"""Real signed WebAuthn fixtures; simulated venue only, never broker access."""
import copy
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from btc_v2_research import demo_activation as a
from btc_v2_research import test_demo_engine as fixtures


class PasskeyTests(unittest.TestCase):
    def setUp(self):
        import cbor2
        from cryptography.hazmat.primitives.asymmetric import ec
        self.key = ec.generate_private_key(ec.SECP256R1())
        n = self.key.public_key().public_numbers()
        self.record = dict(id=a.b64(b"test-only-credential"), enabled=True, sign_count=0,
                           public_key=a.b64(cbor2.dumps({1:2,3:-7,-1:1,-2:n.x.to_bytes(32,"big"),-3:n.y.to_bytes(32,"big")})))
        self.request = a.review_request(revision="a"*40, account="11",
                        evidence={k:"b"*64 for k in a.GATES}, now=1000)

    def assertion(self, *, origin=a.ORIGIN, rp=a.RP_ID, flags=5, count=1, challenge=None):
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        client = a.encoded(dict(type="webauthn.get", origin=origin,
                               challenge=a.b64(a.challenge(self.request) if challenge is None else challenge)))
        auth = hashlib.sha256(rp.encode()).digest()+bytes([flags])+struct.pack(">I",count)
        signature = self.key.sign(auth+hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return dict(id=self.record["id"],rawId=self.record["id"],type="public-key",
                    response=dict(clientDataJSON=a.b64(client),authenticatorData=a.b64(auth),signature=a.b64(signature)))

    def store(self, path):
        # CI is intentionally unprivileged; only root check is mocked for ledger
        # tests. All actual signature/counter/challenge checks run unmodified.
        with patch.object(a.os,"geteuid",return_value=0,create=True), patch.object(a,"secure_parents"):
            return a.ActivationStore(path)

    def test_signed_activation_replay_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"ledger.sqlite3";store=self.store(path);store.issue(self.request)
            assertion=self.assertion()
            grant=store.approve(self.request,assertion,self.record,revision="a"*40,account="11",now=1001)
            self.assertEqual(grant["counter_after"],1);store.db.close()
            store=self.store(path)
            self.assertEqual(store.export(self.request["nonce"]),grant)
            with self.assertRaises(ValueError):store.approve(self.request,assertion,self.record,revision="a"*40,account="11",now=1002)
            store.db.close()

    def test_invalid_signature_origin_rp_uv_challenge_and_counter(self):
        variants=[self.assertion(origin="https://evil.example"),self.assertion(rp="evil.example"),
                  self.assertion(flags=1),self.assertion(challenge=b"wrong"),self.assertion(count=0)]
        bad=self.assertion();bad["response"]["signature"]=a.b64(b"invalid-signature");variants.append(bad)
        for assertion in variants:
            with self.subTest(assertion=variants.index(assertion)):
                with self.assertRaises(Exception):a.verify_assertion(self.request,assertion,self.record,1)

    def test_zero_counter_passkey_nonce_still_cannot_replay(self):
        with tempfile.TemporaryDirectory() as d:
            store=self.store(Path(d)/"ledger");store.issue(self.request)
            assertion=self.assertion(count=0)
            store.approve(self.request,assertion,self.record,revision="a"*40,account="11",now=1001)
            with self.assertRaises(ValueError):store.approve(self.request,assertion,self.record,revision="a"*40,account="11",now=1001)
            store.db.close()

    def test_failed_verification_does_not_consume_request(self):
        with tempfile.TemporaryDirectory() as d:
            store=self.store(Path(d)/"ledger");store.issue(self.request)
            with self.assertRaises(Exception):store.approve(self.request,self.assertion(flags=1),self.record,revision="a"*40,account="11",now=1001)
            self.assertEqual(store.approve(self.request,self.assertion(),self.record,revision="a"*40,account="11",now=1001)["counter_after"],1)
            store.db.close()

    def test_scope_tampering_expiry_and_missing_grant_deny(self):
        for key,value in [("revision","c"*40),("account_sha256","c"*64),("policy",{}),("execution_expires_at",999999)]:
            changed=copy.deepcopy(self.request);changed[key]=value
            with self.assertRaises(ValueError):a.validate_request(changed,revision="a"*40,account="11",now=1001)
        for now in (999,4600):
            with self.assertRaises(ValueError):a.validate_request(self.request,revision="a"*40,account="11",now=now)
        provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:1001)
        self.assertFalse(provider.active())

    def test_runtime_provider_verifies_real_assertion_and_revocation(self):
        grant=dict(request=self.request,assertion=self.assertion(),credential_id=self.record["id"],
                   counter_before=0,counter_after=1,approved_at=1001)
        provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:1002)
        def document(path):return grant if path==a.GRANT else dict(credentials=[self.record])
        with patch.object(a,"secure_document",side_effect=document):
            self.assertTrue(provider.active())
            self.record["enabled"]=False;self.assertFalse(provider.active())
        with patch.object(a,"secure_document",side_effect=PermissionError):self.assertFalse(provider.active())

    def test_continuous_grant_requires_signed_identity_binding_and_remains_revocable(self):
        with self.assertRaises(ValueError):
            a.review_request(revision='a'*40,account='11',evidence={k:'b'*64 for k in a.GATES},duration=None)
        evidence=copy.deepcopy(fixtures.EVIDENCE)
        self.request=a.review_request(revision='a'*40,account='11',evidence={k:'b'*64 for k in a.GATES},
            now=fixtures.NOW,duration=None,identity_binding_sha256=a.binding_digest(evidence))
        grant=dict(request=self.request,assertion=self.assertion(),credential_id=self.record['id'],
                   counter_before=0,counter_after=1,approved_at=fixtures.NOW+1)
        later=fixtures.NOW+365*86400
        provider=a.AuthorizationProvider(revision='a'*40,account='11',clock=lambda:later)
        def document(path):
            if path==a.GRANT:return grant
            if path==a.IDENTITY:return evidence
            return dict(credentials=[self.record])
        from btc_v2_research.demo_commission_service import check_evidence
        with patch.object(a,'secure_document',side_effect=document):
            self.assertTrue(provider.active())
            self.assertTrue(check_evidence(evidence,fixtures.WALLET['result'],now=later,
                                          identity_authorization=provider)['gold_main_isolation_verified'])
            with self.assertRaises(ValueError):check_evidence(evidence,fixtures.WALLET['result'],now=later)
            with self.assertRaises(ValueError):check_evidence(evidence,[dict(user_id='22')],now=later,identity_authorization=provider)
            observed=evidence['observed_utc'];evidence['gold_id']='44'
            self.assertFalse(provider.active());evidence['gold_id']='33'
            self.assertEqual(evidence['observed_utc'],observed)
            self.record['enabled']=False;self.assertFalse(provider.active());self.record['enabled']=True
            evidence['binding_revoked']=True;self.assertFalse(provider.active())

    def test_continuous_lifetime_cannot_be_substituted_without_a_new_signature(self):
        changed=copy.deepcopy(self.request);changed['lifetime']='until_revoked';changed['execution_expires_at']=None
        with self.assertRaises(ValueError):a.validate_request(changed,revision='a'*40,account='11',now=1001)
        changed['identity_binding_sha256']='b'*64
        with self.assertRaises(Exception):a.verify_assertion(changed,self.assertion(),self.record,0)

    def test_transaction_binding_and_http_boundary_expiry(self):
        provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:1002)
        from btc_v2_research.demo_account_binding import Binding
        snapshot=dict(binding=Binding("11","22","33"),sizing=dict(leverage=20,allocation="0.20",settlement="USD",quantity=10,entry_sizing_verified=True),
                      identity=dict(account_identity_verified=True,parent_membership_verified=True,gold_main_isolation_verified=True))
        payload=dict(account="11",product_id=84,action="entry",event="event",fields={"size":10},entry_allocation="0.20")
        transaction=dict(payload=payload,fingerprint=a.digest(payload))
        with patch.object(provider,"active",return_value=True):
            self.assertTrue(provider("entry",snapshot,transaction))
            payload["product_id"]=85;self.assertFalse(provider("entry",snapshot,transaction))
            payload["product_id"]=84;snapshot["sizing"]["leverage"]=10
            self.assertFalse(provider("entry",snapshot,transaction))
        sender=a.AuthorizedSender(provider)
        with patch.object(provider,"active",return_value=False),patch.object(sender.sender,"send") as network:
            with self.assertRaises(PermissionError):sender.send(object())
            network.assert_not_called()

    @unittest.skipUnless(__import__('os').name=="posix","POSIX root configuration permissions")
    def test_worker_writable_activation_paths_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"grant";path.write_text('{}')
            with self.assertRaises(PermissionError):a.secure_document(path)


class LegacyPolicyTests(unittest.TestCase):
    setUp=fixtures.EngineTests.setUp
    snapshot=fixtures.EngineTests.snapshot
    adopt=fixtures.EngineTests.adopt
    def unknown(self):
        self.adopt();s=self.journal.state("position");s["initial_risk"]=None
        self.journal.save_state("position",s)
        self.engine.reconcile(self.snapshot())

    def test_unknown_risk_blocks_every_order_action_even_with_authorization(self):
        self.unknown()
        cases=[("exit",dict(side="buy",size=33)),("protect",dict(side="buy",size=33,kind="take_profit_order",trigger="58000")),
               ("amend",dict(order_id=10,trigger="60500")),("entry",dict(side="buy",size=1,stop="59000",target="62000"))]
        for action,fields in cases:
            result=self.engine.execute(self.snapshot(),event="legacy:"+action,action=action,**fields)
            self.assertEqual(result["reason"],"legacy_position_preserve_until_flat")
        self.assertFalse(self.venue.calls);self.assertEqual(self.venue.orders[10]["stop_price"],"61000")

    def test_legacy_policy_survives_restart_and_clears_only_after_confirmed_flat(self):
        self.unknown();self.journal.close()
        from btc_v2_research.demo_recovery_journal import RecoveryJournal
        self.journal=RecoveryJournal(self.directory.name,"11");self.engine.journal=self.journal
        self.assertEqual(self.journal.state("position")["legacy_recovery_policy"],"preserve_until_flat")
        self.venue.positions=[]
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"flat_with_remaining_orders")
        self.venue.orders={}
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"flat_confirmation_pending")
        self.now+=10;self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"flat")
        self.assertIsNone(self.journal.state("position"));self.assertFalse(self.venue.calls)

    def test_verified_risk_attestation_is_durable_and_does_not_send(self):
        self.unknown();first=self.snapshot();self.now+=10;second=self.snapshot()
        fp=self.journal.adoption_fingerprint(second["positions"],second["orders"])
        from datetime import datetime,timezone
        order=dict(id=1,product_id=84,client_order_id="legacy",state="closed",reduce_only=False,
                   side="sell",size=33,unfilled_size=0,average_fill_price="60000",
                   bracket_stop_loss_price="61000",created_at=datetime.fromtimestamp(self.now-100,timezone.utc).isoformat())
        fills=[dict(id="fill",order_id="1",product_id=84,side="sell",size="33",price="60000")]
        result=self.engine.attest_legacy_risk(first,second,fp,order=order,fills=fills,client_id="legacy",
                                             reserved_stop="61000",reserved_created=self.now-101)
        self.assertEqual(result["status"],"verified");self.assertFalse(self.venue.calls)
        self.journal.close()
        from btc_v2_research.demo_recovery_journal import RecoveryJournal
        self.journal=RecoveryJournal(self.directory.name,"11");self.engine.journal=self.journal
        saved=self.journal.state("position")
        self.assertEqual(saved["initial_risk"],"1000");self.assertIsNone(saved["legacy_recovery_policy"])
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
