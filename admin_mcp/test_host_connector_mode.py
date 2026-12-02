"""Real root claim ledger in an isolated fixture; host effects are simulated."""
import os
import sqlite3
import time
import unittest
from contextlib import closing
from unittest.mock import Mock,patch


@unittest.skipUnless(os.name=='posix','root controller requires Linux file locking')
class HostConnectorModeTests(unittest.TestCase):
    def setUp(self):
        import test_host_operations as fixture
        fixture.HostTests.setUp(self)
        self.grant=dict(version=1,mode='authenticated_connector',operator='alice',actions=['admin_operation'],
            not_before=int(time.time())-1,machine_id='isolated-fixture',transport_evidence_sha256='a'*64)
        self.grant_patch=patch('connector_authorization.load',side_effect=lambda _:dict(self.grant))
        self.grant_patch.start();self.addCleanup(self.grant_patch.stop)
        self.host.records=Mock(side_effect=AssertionError('passkey registry must not be used in connector mode'))
        self.host.passkeys=Mock(side_effect=AssertionError('no passkey verifier in connector mode'))
        self.host.effect=Mock(return_value=dict(status='succeeded',execution_effect='isolated_fixture_effect'))

    def request(self):
        import approval_intent
        args=dict(service='recover-btc-v3-demo.service',action='restart')
        plan=self.host.plan('host_service',args)['plan_digest']
        with closing(sqlite3.connect(self.path)) as db:
            rid,fp=approval_intent.create(db,self.policy,'alice','admin_operation',
                dict(operation='host_service',arguments=args,plan_digest=plan))
        return args,plan,rid,fp

    def execute(self,request):
        args,plan,rid,fp=request
        return self.host.execute('host_service',args,plan,rid,fp)

    def test_root_execution_without_passkey_has_real_one_use_receipt(self):
        request=self.request();result=self.execute(request)
        self.assertEqual(result['status'],'succeeded')
        self.assertTrue(result['host_receipt_recorded'])
        with self.assertRaises(sqlite3.IntegrityError):self.execute(request)
        self.host.effect.assert_called_once()
        self.host.records.assert_not_called();self.host.passkeys.assert_not_called()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM recorded_approvals').fetchone()[0],0)

    def test_policy_change_invalidates_prepared_root_operation(self):
        request=self.request();self.grant['transport_evidence_sha256']='b'*64
        result=self.execute(request)
        self.assertEqual((result['status'],result['execution_effect']),('failed','none'))
        self.assertEqual(result['reason'],'precondition_failed')
        self.assertTrue(result['host_receipt_recorded'])
        self.host.effect.assert_not_called()

    def test_wrong_configured_owner_never_reaches_effect(self):
        request=self.request();self.grant['operator']='other'
        with self.assertRaises(PermissionError):self.execute(request)
        self.host.effect.assert_not_called()

    def test_capabilities_do_not_require_or_advertise_passkeys_in_owner_mode(self):
        result=self.host.capabilities()
        self.assertEqual(result['approval'],'authenticated_connector')
        self.assertEqual(result['status'],'resources_configured')
        self.host.records.assert_not_called()


if __name__=='__main__':unittest.main()
