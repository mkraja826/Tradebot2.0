"""Independent signer uses real immutable intents/claims and fixture keys only."""
import json
import sqlite3
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import approval_intent
import approval_execution
import bootstrap_rollback as rollback
from connector_authorization import FIELD


class BootstrapRollbackTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        approval_intent.initialize(self.db);approval_execution.initialize(self.db)
        self.key=Ed25519PrivateKey.generate();self.private=self.key.private_bytes_raw()
        now=int(time.time())
        self.grant=dict(version=1,mode='authenticated_connector',operator='fixture-owner',
                        actions=[rollback.ACTION],not_before=now-1,machine_id='fixture',transport_evidence_sha256='a'*64)
        self.policy=dict(operators=['fixture-owner'],allowed_actions=[rollback.ACTION],**{FIELD:self.grant})
        self.params=dict(root=rollback.ROOT,from_commit='b'*40,commit_sha='a'*40,
                         from_manifest_sha256='c'*64,to_manifest_sha256='d'*64,
                         target=dict(project='fixture',zone='fixture',instance='fixture',instance_id='1'))

    def request(self):
        return approval_intent.create(self.db,self.policy,'fixture-owner',rollback.ACTION,self.params)

    def issue(self,rid,fp):return rollback.issue(self.db,self.policy,'fixture-owner',rid,fp,self.private)

    def test_real_independent_signature_exact_scope_and_one_use(self):
        rid,fp=self.request();auth,sig=self.issue(rid,fp)
        from approval_audit_chain import canonical
        self.key.public_key().verify(sig,rollback.DOMAIN+canonical(auth))
        self.assertEqual((auth['root'],auth['from'],auth['to'],auth['nonce']),
                         (rollback.ROOT,'b'*40,'a'*40,rid))
        self.assertEqual(auth['target'],self.params['target'])
        self.assertEqual(auth['from_manifest_sha256'],'c'*64)
        self.assertEqual(auth['to_manifest_sha256'],'d'*64)
        self.assertLessEqual(auth['expires']-auth['created'],300)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],1)
        with self.assertRaises(PermissionError):self.issue(rid,fp)

    def test_legacy_owner_grant_does_not_enable_new_action(self):
        rid,fp=self.request();self.grant['actions']=['admin_operation','upgrade_admin']
        with self.assertRaises(PermissionError):self.issue(rid,fp)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],0)

    def test_disabled_signer_scope_wrong_fingerprint_and_expiry_leave_no_claim(self):
        rid,fp=self.request()
        with self.assertRaises(PermissionError):self.issue(rid,'0'*64)
        self.policy['allowed_actions']=[]
        with self.assertRaises(PermissionError):self.issue(rid,fp)
        self.policy['allowed_actions']=[rollback.ACTION]
        with patch('approval_intent.time.time',return_value=int(time.time())+301):
            with self.assertRaises(ValueError):self.issue(rid,fp)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],0)

    def test_no_passkey_fallback_or_manufactured_approval_rows(self):
        rid,fp=self.request();del self.policy[FIELD]
        with self.assertRaises(PermissionError):self.issue(rid,fp)
        tables={row[0] for row in self.db.execute('SELECT name FROM sqlite_master')}
        self.assertNotIn('recorded_approvals',tables)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],0)

    def test_tampered_intent_cannot_change_vm_or_hashes(self):
        rid,fp=self.request()
        raw=self.db.execute('SELECT payload FROM admin_intents WHERE request_id=?',(rid,)).fetchone()[0]
        intent=json.loads(raw);intent['parameters']['target']['instance_id']='2'
        self.db.execute('UPDATE admin_intents SET payload=? WHERE request_id=?',(json.dumps(intent),rid));self.db.commit()
        with self.assertRaises(ValueError):self.issue(rid,fp)

    def test_post_claim_signing_failure_stays_consumed(self):
        rid,fp=self.request()
        with patch('cryptography.hazmat.primitives.asymmetric.ed25519.Ed25519PrivateKey.from_private_bytes',side_effect=RuntimeError('fixture interruption')):
            with self.assertRaises(RuntimeError):self.issue(rid,fp)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM execution_claims').fetchone()[0],1)
        with self.assertRaises(PermissionError):self.issue(rid,fp)

    def test_invalid_roots_revisions_manifests_and_vm_fields_denied(self):
        for changes in (dict(root='/tmp/other'),dict(commit_sha='b'*40),dict(from_manifest_sha256='wrong'),
                        dict(target=dict(self.params['target'],extra='wrong'))):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):rollback.parameters(dict(self.params,**changes))


if __name__=='__main__':unittest.main()
