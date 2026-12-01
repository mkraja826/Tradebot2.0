"""Real ES256 proofs against the independent root ledger; ephemeral keys only."""
from contextlib import closing
import sqlite3
import tempfile
from pathlib import Path
import time
import unittest
from unittest.mock import patch
import approval_intent
import approval_webauthn
from host_passkey import Passkeys,encode
import test_approval_crypto as crypto_fixture


class RootPasskeyTests(unittest.TestCase):
    assertion=crypto_fixture.CryptoTests.assertion

    def setUp(self):
        crypto_fixture.CryptoTests.setUp(self)
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'root.sqlite'
        self.policy['allowed_actions']=['admin_operation']
        self.rid,self.fp=approval_intent.create(self.db,self.policy,'alice','admin_operation',
            dict(operation='host_service',arguments=dict(service='recover-btc-v3-demo.service',action='restart'),plan_digest='a'*64))
        self.intent,_=approval_intent.load(self.db,self.rid,'alice')
        public=self.db.execute('SELECT public_key FROM credentials').fetchone()[0]
        self.record=dict(id=encode(self.cid),public_key=encode(public),operator='alice',sign_count=0,enabled=True)
        self.root=Passkeys(self.path,'alice',[self.record])
        self.opts=self.root.options(self.intent,self.fp)

    def test_real_signature_persists_and_production_ledger_alone_is_insufficient(self):
        with self.assertRaises(PermissionError):self.root.approved(self.intent,self.fp)
        result=self.root.complete(self.intent,self.fp,self.assertion())
        self.assertTrue(result['independent_root_verification'])
        reopened=Passkeys(self.path,'alice',[self.record])
        self.assertTrue(reopened.approved(self.intent,self.fp))
        with self.assertRaises(PermissionError):reopened.complete(self.intent,self.fp,self.assertion())
        with self.assertRaises(PermissionError):reopened.options(self.intent,self.fp)

    def test_invalid_signature_origin_rp_uv_and_scope_are_rejected(self):
        for overrides in (dict(bad=True),dict(origin='https://elsewhere.example'),dict(rp='elsewhere.example'),dict(flags=1),dict(challenge=encode(b'x'*32))):
            with self.subTest(overrides=overrides):
                self.opts=self.root.options(self.intent,self.fp)
                with self.assertRaises(Exception):self.root.complete(self.intent,self.fp,self.assertion(**overrides))
                with self.assertRaises(PermissionError):self.root.approved(self.intent,self.fp)
        changed=dict(self.intent,parameters=dict(self.intent['parameters'],plan_digest='b'*64))
        with self.assertRaises(PermissionError):self.root.complete(changed,self.fp,self.assertion())

    def test_expiry_and_root_credential_revocation(self):
        now=time.time();self.root.clock=lambda:now+61
        with self.assertRaises(PermissionError):self.root.complete(self.intent,self.fp,self.assertion())
        self.root.clock=time.time;self.opts=self.root.options(self.intent,self.fp)
        self.root.complete(self.intent,self.fp,self.assertion())
        self.record['enabled']=False
        with self.assertRaises((PermissionError,StopIteration)):self.root.approved(self.intent,self.fp)

    def test_gateway_and_root_verify_the_same_real_signature_independently(self):
        def socket_call(path,uid,method,**fields):
            self.assertEqual((path,uid),('/run/recover-admin-host.sock',0))
            self.assertEqual(fields['request_id'],self.rid);self.assertEqual(fields['fingerprint'],self.fp)
            if method=='options':return self.root.options(self.intent,self.fp)
            if method=='approve':return self.root.complete(self.intent,self.fp,fields['response'])
            raise AssertionError('unexpected root RPC')
        with patch('operation_ipc.call',side_effect=socket_call):
            self.opts=approval_webauthn.options(self.db,self.policy,'alice',self.rid,self.fp)
            result=approval_webauthn.complete(self.db,self.policy,'alice',self.rid,self.fp,self.opts['challenge'],self.assertion())
        self.assertEqual(result['status'],'approved');self.assertTrue(self.root.approved(self.intent,self.fp))
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM recorded_approvals').fetchone()[0],1)

    def test_gateway_cannot_approve_if_root_is_unavailable(self):
        with patch('operation_ipc.call',side_effect=ConnectionError('root unavailable')):
            with self.assertRaises(ConnectionError):approval_webauthn.options(self.db,self.policy,'alice',self.rid,self.fp)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM recorded_approvals').fetchone()[0],0)


if __name__=='__main__':unittest.main()
