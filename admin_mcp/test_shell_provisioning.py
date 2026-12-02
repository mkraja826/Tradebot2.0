"""Provisioning respects the actual root-selected authentication mode."""
import unittest
from unittest.mock import Mock,patch
from install_shell_operations import provisioning_authorization


class ShellProvisioningTests(unittest.TestCase):
    def test_owner_mode_needs_no_passkey_registry(self):
        records=Mock(side_effect=AssertionError('legacy registry must not be opened'))
        with patch('connector_authorization.load',return_value={'actions':['admin_operation']} ) as load:
            self.assertEqual(provisioning_authorization('owner',records),'authenticated_connector')
        load.assert_called_once_with('owner')
        records.assert_not_called()

    def test_release_only_policy_cannot_provision_shell_authority(self):
        records=Mock(return_value=[dict(enabled=True,operator='owner')])
        with patch('connector_authorization.load',return_value={'actions':['upgrade_admin']}):
            with self.assertRaises(PermissionError):provisioning_authorization('owner',records)
        records.assert_not_called()

    def test_invalid_root_policy_does_not_fall_back_to_passkeys(self):
        records=Mock(return_value=[dict(enabled=True,operator='owner')])
        with patch('connector_authorization.load',side_effect=PermissionError('wrong host or owner')):
            with self.assertRaises(PermissionError):provisioning_authorization('owner',records)
        records.assert_not_called()

    def test_legacy_mode_still_requires_enabled_matching_public_record(self):
        with patch('connector_authorization.load',return_value=None):
            for rows in ([],[dict(enabled=False,operator='owner')],[dict(enabled=True,operator='other')]):
                with self.subTest(rows=rows):
                    with self.assertRaises(PermissionError):provisioning_authorization('owner',lambda:rows)
            self.assertEqual(provisioning_authorization('owner',lambda:[dict(enabled=True,operator='owner')]),
                             'transaction_bound_independent_passkey')
