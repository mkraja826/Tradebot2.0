import unittest
import tempfile
import hashlib
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

class ReleaseTests(unittest.TestCase):
    def test_release_integrity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"service.py"
            p.write_bytes(b"candidate")
            manifest={p.name:hashlib.sha256(b"candidate").hexdigest()}
            self.assertTrue(verify_release(d,manifest))
            p.write_bytes(b"modified")
            with self.assertRaises(ValueError): verify_release(d,manifest)
    def test_rollback_preserves_state(self):
        self.assertTrue(rollback_plan("a"*40,"b"*40,schema_compatible=True)["preserve_retention_database"])
        with self.assertRaises(ValueError): rollback_plan("a"*40,"b"*40,schema_compatible=False)

    def test_executable_install_and_rollback(self):
        import subprocess
        import sys
        import json
        from approval_retention_install import activate
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            state=root/"retention.sqlite"
            state.write_bytes(b"retained state")
            manifest=root/"manifest.json"
            manifest.write_text(json.dumps({"service.py":hashlib.sha256(b"candidate").hexdigest()}))
            for commit in ("a"*40,"b"*40):
                release=root/"releases"/commit
                release.mkdir(parents=True)
                (release/"service.py").write_bytes(b"candidate")
            cli=[sys.executable,str(Path(__file__).with_name("approval_retention_install.py")),d]
            subprocess.run(cli+["a"*40,str(manifest)],check=True)
            subprocess.run(cli+["b"*40,str(manifest),"--rollback-from","a"*40],check=True)
            self.assertEqual((root/"active").resolve(),root/"releases"/("b"*40))
            self.assertEqual(state.read_bytes(),b"retained state")
            with self.assertRaises(ValueError):
                activate(root,"a"*40,{},rollback_from="b"*40)
