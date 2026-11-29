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
        import subprocess,sys,json,sqlite3
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from approval_signed_release import DOMAIN
        from approval_audit_chain import canonical
        with tempfile.TemporaryDirectory(dir="/tmp") as d:
            root=Path(d)
            (root/"ISOLATED_TEST_ONLY").touch()
            state=root/"retention.sqlite"
            with sqlite3.connect(state) as db:
                db.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO remote_checkpoints VALUES ('isolated',1,?)",("a"*64,))
            before=state.read_bytes()
            key=Ed25519PrivateKey.generate()
            (root/"pub").write_bytes(key.public_key().public_bytes_raw())
            cli=[sys.executable,str(Path(__file__).with_name("approval_retention_install.py")),d]
            for commit in ("a"*40,"b"*40):
                release=root/"releases"/commit
                release.mkdir(parents=True)
                (release/"service.py").write_bytes(b"candidate")
                manifest={"commit":commit,"schema":1,"files":{"service.py":hashlib.sha256(b"candidate").hexdigest()}}
                (root/"manifest").write_text(json.dumps(manifest))
                (root/"sig").write_bytes(key.sign(DOMAIN+canonical(manifest)))
                args=cli+[commit,str(root/"manifest"),"--signature",str(root/"sig"),"--public-key",str(root/"pub")]
                if commit=="b"*40: args+=["--rollback-from","a"*40]
                subprocess.run(args,check=True)
            self.assertEqual((root/"active").resolve(),root/"releases"/("b"*40))
            self.assertEqual(state.read_bytes(),before)
            with sqlite3.connect(state) as db: db.execute("PRAGMA user_version=2")
            self.assertNotEqual(subprocess.run(args,capture_output=True).returncode,0)
