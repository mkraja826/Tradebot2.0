"""Offline validation of independent signer commissioning inputs."""
import unittest
from pathlib import Path
from rollback_signer_runtime import runtime_path,render_unit,ROOT

class SignerRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.commit="a"*40
        self.template=Path(__file__).with_name("systemd").joinpath("recover-rollback@.service").read_bytes()

    def test_version_pinned_service(self):
        unit=render_unit(self.template,self.commit)
        self.assertIn(str(ROOT/self.commit/"bootstrap"/"rollback_signer_runtime.py"),unit)
        self.assertNotIn("%i",unit)
        self.assertNotIn("Conflicts=recover-rollback.service",unit)
        self.assertIn("User=recover-rollback\n",unit)
        self.assertIn("Group=recover-rollback-ipc\n",unit)
        self.assertIn("InaccessiblePaths=-/var/lib/recover-approval -/opt/recover-admin-v2/bootstrap",unit)
        self.assertNotIn("StateDirectory=",unit)
        self.assertIn("ReadWritePaths=/var/lib/recover-rollback",unit)

    def test_bad_revision_denied(self):
        for bad in ("latest","../bootstrap","a"*39,"a"*41,"a"*40+"\n","A"*40):
            with self.assertRaises(ValueError):runtime_path(bad)

    def test_unexpected_template_denied(self):
        for bad in (b"[Service]\nExecStart=/bin/false\n",self.template+b"\n# %x\n"):
            with self.assertRaises(ValueError):render_unit(bad,self.commit)

    def test_isolated_runtime_location(self):
        self.assertEqual(runtime_path(self.commit),Path("/opt/recover-admin-v2/rollback-signer-candidates")/self.commit)
