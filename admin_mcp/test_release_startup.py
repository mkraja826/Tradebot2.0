import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess
import approval_release_startup as startup

class StartupTests(unittest.TestCase):
    def test_configuration_and_restart(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            key=b"k"*32
            for name,data in (("release.pub",key),("trusted-release.sha256",hashlib.sha256(key).hexdigest().encode())):
                (root/name).write_bytes(data)
                (root/name).chmod(0o600)
            cfg={"root":d,"operator":"alice","policy":{"operators":["alice"],"allowed_actions":["activate_isolated"],"rp_id":"tradingbot.micirql.com","origin":"https://tradingbot.micirql.com"},"health_port":18799,"rollback_uid":os.geteuid()+1}
            with patch.object(startup,"read_config",return_value=cfg):
                manager=startup.load("/etc/isolated.json")
                with patch.object(startup.subprocess,"run") as run:
                    manager.restart("a"*40)
                    self.assertEqual(run.call_args.args[0],["/usr/bin/systemctl","--user","restart","recover-release-isolated.service"])
                    self.assertTrue(run.call_args.kwargs["check"])
                    run.side_effect=subprocess.CalledProcessError(1,["systemctl"])
                    with self.assertRaises(subprocess.CalledProcessError): manager.restart("a"*40)
                cfg["root"]="/opt/recover-trading"
                with self.assertRaises(ValueError): startup.load("/etc/isolated.json")

    def test_unsafe_config(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"config.json"
            path.write_text("{}")
            path.chmod(0o666)
            with self.assertRaises(PermissionError): startup.read_config(path)
            link=Path(d)/"link"
            link.symlink_to(path)
            with self.assertRaises(ValueError): startup.read_config(link)
