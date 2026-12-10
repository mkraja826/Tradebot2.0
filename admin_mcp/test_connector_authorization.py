"""Noninteractive owner mode never manufactures WebAuthn approvals."""
import time
import os
import unittest
from connector_authorization import FIELD,validate,connector_authorized
import test_admin_operations as fixtures


def grant():
    return dict(version=1,mode='authenticated_connector',operator='alice',actions=['admin_operation'],
                not_before=int(time.time())-1,machine_id='isolated-fixture',transport_evidence_sha256='a'*64)


class ConnectorClaimTests(unittest.TestCase):
    execute=fixtures.OperationTests.execute

    def setUp(self):
        fixtures.OperationTests.setUp(self)
        self.policy[FIELD]=grant()

    def test_request_has_no_browser_approval_step(self):
        request=self.manager.request('run_tests',{})
        self.assertEqual(request['status'],'ready_to_execute')
        self.assertNotIn('approval_url',request)
        self.assertEqual(request['authorization'],'authenticated_connector')

    def test_authenticated_execution_has_no_fabricated_passkey_records(self):
        request=self.manager.request('run_tests',{})
        result=self.execute(request)
        self.assertEqual(result['status'],'succeeded')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM recorded_approvals').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM credentials').fetchone()[0],0)
        self.assertEqual(result,self.manager.status(request['request_id']))
        with self.assertRaises(PermissionError):self.execute(request)

    def test_disabled_mode_does_not_reuse_connector_authority(self):
        request=self.manager.request('run_tests',{})
        del self.policy[FIELD]
        with self.assertRaises(PermissionError):self.execute(request)

    def test_changed_fingerprint_and_preexisting_request_denied(self):
        request=self.manager.request('run_tests',{})
        with self.assertRaises(PermissionError):self.manager.execute(request['request_id'],'b'*64)
        self.policy[FIELD]['not_before']=int(time.time())
        with self.connect() as db:
            import approval_intent
            intent,fp=approval_intent.load(db,request['request_id'],'alice')
        # No clock delay: evaluate the old-intent boundary directly.
        intent['created']=self.policy[FIELD]['not_before']-1
        with self.assertRaises(PermissionError):connector_authorized(self.policy,'alice',intent)


class ConnectorPolicyTests(unittest.TestCase):
    def test_wrong_owner_and_unscoped_or_future_grants_rejected(self):
        for changes in (dict(operator='other'),dict(actions=['arbitrary']),dict(not_before=int(time.time())+60),
                        dict(mode='unauthenticated'),dict(transport_evidence_sha256='missing')):
            item=dict(grant(),**changes)
            with self.subTest(changes=changes):
                with self.assertRaises(PermissionError):validate(item,'alice')

    def test_caller_cannot_select_mode_through_intent(self):
        policy=dict(operators=['alice'],allowed_actions=['admin_operation'])
        intent=dict(operator='alice',action='admin_operation',created=int(time.time()),
                    authorization='authenticated_connector')
        self.assertFalse(connector_authorized(policy,'alice',intent))


class ConnectorReleaseTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        import approval_intent,approval_execution
        self.db=sqlite3.connect(':memory:');self.addCleanup(self.db.close)
        approval_intent.initialize(self.db);approval_execution.initialize(self.db)
        self.policy=dict(operators=['alice'],allowed_actions=['upgrade_admin','rollback_version'],**{FIELD:grant()})
        self.policy[FIELD]['actions']=['upgrade_admin','rollback_version']

    def request(self,action):
        import approval_intent
        return approval_intent.create(self.db,self.policy,'alice',action,
            dict(root=approval_intent.VM_ROOT,from_commit='a'*40,commit_sha='b'*40))

    def test_release_still_requires_exact_source_target_and_one_use(self):
        import approval_execution,approval_intent
        rid,fp=self.request('upgrade_admin')
        with self.assertRaises(PermissionError):
            approval_execution.claim(self.db,self.policy,'alice',rid,fp,'b'*40,
                                     activation_root=approval_intent.VM_ROOT,source='c'*40)
        result=approval_execution.claim(self.db,self.policy,'alice',rid,fp,'b'*40,
                                       activation_root=approval_intent.VM_ROOT,source='a'*40)
        self.assertEqual(result['status'],'claimed')
        approval_execution.record_outcome(self.db,rid,'succeeded')
        with self.assertRaises(PermissionError):
            approval_execution.claim(self.db,self.policy,'alice',rid,fp,'b'*40,
                                     activation_root=approval_intent.VM_ROOT,source='a'*40)

    @unittest.skipUnless(os.name=='posix','rollback signer uses Linux file locking')
    def test_rollback_requires_independent_passkey_even_with_connector_grant(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_rollback_issue import issue
        from passkey_store import CredentialStore
        import approval_webauthn
        CredentialStore(self.db)
        approval_webauthn.initialize(self.db)
        rid,fp=self.request('rollback_version')
        key=Ed25519PrivateKey.generate()
        with self.assertRaisesRegex(PermissionError,'passkey approval unavailable'):
            issue(self.db,self.policy,'alice',rid,fp,key.private_bytes_raw())
        self.assertEqual(self.db.execute('SELECT count(*) FROM execution_claims').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM recorded_approvals').fetchone()[0],0)

    @unittest.skipUnless(os.name=='posix','rollback signer uses Linux file locking')
    def test_independent_assertion_preserves_signed_one_shot_rollback(self):
        # All credentials and keys below are disposable cryptographic fixtures.
        import base64,hashlib,json,cbor2
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from passkey_store import CredentialStore
        import approval_webauthn
        from approval_rollback_issue import issue
        from approval_rollback_authorization import DOMAIN
        from approval_audit_chain import canonical
        CredentialStore(self.db)
        approval_webauthn.initialize(self.db)
        self.policy.update(rp_id='tradingbot.micirql.com',origin='https://tradingbot.micirql.com')
        credential=ec.generate_private_key(ec.SECP256R1())
        p=credential.public_key().public_numbers()
        public=cbor2.dumps({1:2,3:-7,-1:1,-2:p.x.to_bytes(32,'big'),-3:p.y.to_bytes(32,'big')})
        cid=b'isolated-rollback-fixture'
        self.db.execute('INSERT INTO credentials VALUES (?,?,?,?)',(cid,'alice',public,0))
        self.db.commit()
        rid,fp=self.request('rollback_version')
        options=approval_webauthn.options(self.db,self.policy,'alice',rid,fp)
        enc=lambda b:base64.urlsafe_b64encode(b).decode().rstrip('=')
        client=json.dumps({'type':'webauthn.get','challenge':options['challenge'],
                           'origin':self.policy['origin'],'crossOrigin':False}).encode()
        authdata=hashlib.sha256(self.policy['rp_id'].encode()).digest()+bytes([5])+(1).to_bytes(4,'big')
        sig=credential.sign(authdata+hashlib.sha256(client).digest(),ec.ECDSA(hashes.SHA256()))
        response={'id':enc(cid),'rawId':enc(cid),'type':'public-key','response':{
            'clientDataJSON':enc(client),'authenticatorData':enc(authdata),'signature':enc(sig),'userHandle':None},
            'clientExtensionResults':{}}
        self.assertEqual(approval_webauthn.complete(self.db,self.policy,'alice',rid,fp,options['challenge'],response)['status'],'approved')
        key=Ed25519PrivateKey.generate()
        auth,signature=issue(self.db,self.policy,'alice',rid,fp,key.private_bytes_raw())
        key.public_key().verify(signature,DOMAIN+canonical(auth))
        self.assertEqual(auth['nonce'],rid)
        with self.assertRaises(PermissionError):
            issue(self.db,self.policy,'alice',rid,fp,key.private_bytes_raw())
