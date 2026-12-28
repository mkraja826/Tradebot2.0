"""Offline checks. No signing, live registry mutation or engine startup."""
from io import BytesIO
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from gold_release_registry import Registry
import gold_v42_registry as v


class Review(unittest.TestCase):
    def test_policy_requires_every_exact_pin_and_types(self):
        v.verify_policy(json.dumps(v.POLICY).encode())
        for name in v.POLICY:
            changed = dict(v.POLICY)
            changed[name] = 0 if name == "deployment_authorized" else None
            with self.subTest(field=name), self.assertRaises(PermissionError):
                v.verify_policy(json.dumps(changed).encode())

    def test_mixed_identity_cannot_fall_back(self):
        with self.assertRaisesRegex(PermissionError, "wrong V4.2 identity"):
            Registry(Path("unused")).inspect(v.PROFILE.commit, v.PREVIOUS.manifest)

    def test_missing_policy_or_unsigned_stage_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = Registry(root, policy=root / "gold-release-policy.json",
                                staging_root=root, trust=lambda p:p, directory=lambda p:p)
            with self.assertRaises(FileNotFoundError):
                registry.inspect(v.PROFILE.commit, v.PROFILE.manifest)
            (root / "gold-v42-release-policy.json").write_text(json.dumps(v.POLICY))
            stage = root / v.PROFILE.commit / "package"
            stage.mkdir(parents=True)
            for name in ("runtime.tar.gz","source.tar.gz","ema-release-manifest.json"):
                (stage / name).write_bytes(b"untrusted")
            with self.assertRaises(PermissionError):
                registry.register(v.PROFILE.commit, v.PROFILE.manifest)
            self.assertFalse((root / "gold-release-registry").exists())

    def test_inventory_and_archive_types(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.REGTYPE):
            raw = BytesIO()
            with tarfile.open(fileobj=raw, mode="w:gz") as output:
                item = tarfile.TarInfo("clean_gold/v42.py")
                item.type = kind
                output.addfile(item)
            with self.assertRaises(PermissionError):
                v.verify_tree(raw.getvalue(), v.PROFILE)


if __name__ == "__main__":
    unittest.main()
