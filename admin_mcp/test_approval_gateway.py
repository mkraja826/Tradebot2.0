"""Exercise the production launcher contract without production credentials."""
from pathlib import Path
import stat
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if sys.platform == 'win32':
    raise unittest.SkipTest('production gateway uses Linux service identities')

import approval_gateway as gateway


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(approval_database=str(gateway.DATABASE), policy={}, access={})
        self.info = SimpleNamespace(st_mode=stat.S_IFREG | 0o600, st_uid=101, st_nlink=1)
        self.enterContext(patch.object(gateway.pwd, 'getpwnam', side_effect=lambda name:
            SimpleNamespace(pw_uid={'recover-approval':101, 'recover-rollback':102}[name])))
        self.enterContext(patch.object(gateway.os, 'geteuid', return_value=101))
        self.enterContext(patch.object(gateway, 'read_config', return_value=self.cfg))
        self.enterContext(patch.object(Path, 'resolve', autospec=True, side_effect=lambda p:p))
        self.enterContext(patch.object(Path, 'lstat', return_value=self.info))
        self.keys = self.enterContext(patch.object(gateway, 'load_keys'))
        self.application = self.enterContext(patch.object(gateway, 'application'))

    def test_production_launch_binds_protected_rollback_peer(self):
        self.assertIs(gateway.build(), self.application.return_value)
        args, kwargs = self.application.call_args
        self.assertEqual(kwargs, {'rollback_peer':('/run/recover-rollback/signer.sock', 102)})
        self.assertIs(args[3], gateway.load_keys)
        self.keys.assert_called_once_with()
        with patch.object(gateway.sqlite3, 'connect') as connect:
            args[0]()
            connect.assert_called_once_with(gateway.DATABASE.as_uri()+'?mode=rw', uri=True, timeout=5)

    def test_no_root_or_shared_signer_identity(self):
        for uid in (0, 102):
            with self.subTest(uid=uid), patch.object(gateway.os, 'geteuid', return_value=uid):
                with self.assertRaises(PermissionError): gateway.build()
        with patch.object(gateway.pwd, 'getpwnam', return_value=SimpleNamespace(pw_uid=101)):
            with self.assertRaises(PermissionError): gateway.build()
        self.application.assert_not_called()

    def test_untrusted_registry_and_path_fail_before_listener(self):
        for attr, value in [('st_uid', 102), ('st_mode', stat.S_IFREG | 0o640),
                            ('st_mode', stat.S_IFLNK | 0o600), ('st_nlink', 2)]:
            with self.subTest(attr=attr, value=value), patch.object(self.info, attr, value):
                with self.assertRaises(PermissionError): gateway.build()
        self.cfg['approval_database']='/tmp/other.sqlite'
        with self.assertRaises(PermissionError): gateway.build()
        self.application.assert_not_called()

    def test_stale_access_cache_fails_closed(self):
        self.keys.side_effect=ValueError('stale cache')
        with self.assertRaises(ValueError): gateway.build()
        self.application.assert_not_called()


if __name__ == '__main__': unittest.main()
