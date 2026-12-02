"""Isolated owner authorization fixtures; no exchange requests or credentials."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from btc_v2_research import demo_activation as a
from btc_v2_research import demo_owner_authorization as owner


class OwnerAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.identity=dict(source='isolated-fixture',observed_utc='2026-12-02T00:00:00Z',
            selected_account='BTC fixture',btc_id='11',parent_id='1',gold_id='22',
            btc_margin_mode='isolated',gold_margin_mode='isolated',independent_ui_membership_observed=True)
        self.request=a.review_request(revision='a'*40,account='11',evidence={k:'b'*64 for k in a.GATES},
            now=1000,duration=None,identity_binding_sha256=a.binding_digest(self.identity))
        self.policy=dict(version=1,mode='authenticated_owner',enabled=True,operator='fixture-owner',
            revision='a'*40,account_sha256=hashlib.sha256(b'11').hexdigest(),
            identity_binding_sha256=self.request['identity_binding_sha256'],policy=a.POLICY.copy(),
            not_before=999,machine_id='isolated-machine',transport_evidence_sha256='c'*64)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        with patch.object(a.os,'geteuid',return_value=0,create=True),patch.object(a,'secure_parents'):
            self.store=a.ActivationStore(Path(self.temp.name)/'ledger.sqlite')
        self.addCleanup(self.store.db.close)
        self.store.issue(self.request)

    def authorize(self):
        with patch.object(a.os,'geteuid',return_value=0,create=True),patch.object(Path,'read_text',return_value='isolated-machine'):
            return self.store.authorize_owner(self.request,self.policy,revision='a'*40,account='11',now=1001)

    def test_root_owner_grant_is_durable_without_fabricated_passkey(self):
        grant=self.authorize()
        self.assertEqual(grant,self.store.export(self.request['nonce']))
        self.assertNotIn('assertion',grant)
        self.assertNotIn('credential_id',grant)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM counters').fetchone()[0],0)
        with self.assertRaises(ValueError):self.authorize()

    def test_nonroot_cannot_authorize_or_consume_request(self):
        with patch.object(a.os,'geteuid',return_value=1000,create=True):
            with self.assertRaises(PermissionError):
                self.store.authorize_owner(self.request,self.policy,revision='a'*40,account='11',now=1001)
        self.assertEqual(self.store.db.execute('SELECT used FROM requests').fetchone()[0],0)

    def test_scope_changes_are_denied(self):
        for changes in (dict(revision='d'*40),dict(account_sha256='d'*64),dict(enabled=False),
                        dict(machine_id='another-machine'),dict(policy=dict(a.POLICY,leverage=10)),
                        dict(identity_binding_sha256='d'*64),dict(transport_evidence_sha256='unverified')):
            policy=dict(self.policy,**changes)
            with self.subTest(changes=changes):
                with self.assertRaises(PermissionError):
                    owner.validate(policy,self.request,revision='a'*40,account='11',now=1002,machine_id='isolated-machine')

    def test_runtime_rechecks_revocation_identity_and_http_boundary(self):
        grant=self.authorize()
        documents={a.GRANT:grant,a.IDENTITY:self.identity,owner.POLICY_PATH:self.policy}
        provider=a.AuthorizationProvider(revision='a'*40,account='11',clock=lambda:1002)
        with patch.object(a,'secure_document',side_effect=lambda path:copy.deepcopy(documents[path])),patch.object(Path,'read_text',return_value='isolated-machine'):
            self.assertTrue(provider.active())
            self.assertTrue(provider.durable_identity(self.identity))
            self.policy['enabled']=False
            self.assertFalse(provider.active())
            with self.assertRaises(PermissionError):a.AuthorizedSender(provider).send(None)
            self.policy['enabled']=True
            self.identity['binding_revoked']=True
            self.assertFalse(provider.active())

    def test_modified_grant_and_expired_scope_fail(self):
        grant=self.authorize()
        changed=copy.deepcopy(grant);changed['request_sha256']='f'*64
        self.assertFalse(owner.approved(changed,revision='a'*40,account='11',now=1002,
            read_document=lambda _:self.policy,machine_id='isolated-machine'))
        limited=a.review_request(revision='a'*40,account='11',evidence={k:'b'*64 for k in a.GATES},
            now=1000,duration=60,identity_binding_sha256=self.request['identity_binding_sha256'])
        with self.assertRaises(ValueError):
            owner.validate(self.policy,limited,revision='a'*40,account='11',now=1060,machine_id='isolated-machine')

    def test_every_order_still_checks_demo_account_product_and_sizing(self):
        grant=self.authorize()
        documents={a.GRANT:grant,a.IDENTITY:self.identity,owner.POLICY_PATH:self.policy}
        provider=a.AuthorizationProvider(revision='a'*40,account='11',clock=lambda:1002)
        snapshot=dict(sizing=dict(leverage=20,allocation='0.20',settlement='USD'),
            binding=SimpleNamespace(btc_id='11'),identity=dict(account_identity_verified=True,
            parent_membership_verified=True,gold_main_isolation_verified=True))
        def transaction(**changes):
            payload=dict(action='entry',account='11',product_id=84,**changes)
            return dict(payload=payload,fingerprint=a.digest(payload))
        with patch.object(a,'secure_document',side_effect=lambda path:copy.deepcopy(documents[path])),patch.object(Path,'read_text',return_value='isolated-machine'):
            self.assertTrue(provider('entry',snapshot,transaction()))
            for key,value in [('account','main'),('product_id',85),('action','cancel')]:
                tx=transaction();tx['payload'][key]=value;tx['fingerprint']=a.digest(tx['payload'])
                self.assertFalse(provider('entry',snapshot,tx))
            snapshot['sizing']['allocation']='1.00'
            self.assertFalse(provider('entry',snapshot,transaction()))
            snapshot['sizing']['allocation']='0.20'
            snapshot['identity']['gold_main_isolation_verified']=False
            self.assertFalse(provider('entry',snapshot,transaction()))


if __name__=='__main__':unittest.main()
