"""Verify the independent, unsigned Gold source overlay without touching any runtime."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "releases/gold-management-amendment"
OVERLAY = ROOT / "releases/gold-flat-history-diagnostic/overlay.json"
EXPECTED_PATHS = {
    "recover_trading/gold_v2_episode.py",
    "recover_trading/gold_v2_controller.py",
    "tests/test_gold_v2_episode.py",
}

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

class GoldFlatHistoryOverlayTests(unittest.TestCase):
    def test_exact_baseline_and_independent_candidate(self):
        spec = json.loads(OVERLAY.read_bytes())
        self.assertEqual(spec["state"], "offline_review_only")
        self.assertEqual((spec["symbol"], spec["environment"]), ("XAUTUSD", "demo"))
        self.assertFalse(spec["signature_verified"])
        self.assertFalse(spec["deployment_authorized"])
        raw = (BASE / "management-amendment-manifest.json").read_bytes()
        self.assertEqual(sha(raw), spec["baseline_manifest_sha256"])
        inventory = json.loads(raw)["sha256"]
        self.assertEqual(len(inventory), 166)
        self.assertEqual({x["path"] for x in spec["overlay"]}, EXPECTED_PATHS)
        self.assertEqual(len(spec["overlay"]), len(EXPECTED_PATHS))
        with tempfile.TemporaryDirectory(prefix="gold-flat-history-offline-") as tmp:
            stage = Path(tmp)
            for name, digest in inventory.items():
                src = BASE / "source" / name
                self.assertFalse(src.is_symlink())
                data = src.read_bytes()
                self.assertEqual(sha(data), digest, name)
                dst = stage / name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            for change in spec["overlay"]:
                dst = stage / change["path"]
                self.assertEqual(blob(dst.read_bytes()), change["base_blob"])
                candidate = change["source"].encode()
                self.assertEqual(blob(candidate), change["review_blob"])
                self.assertNotEqual(blob(candidate), change["base_blob"])
                dst.write_bytes(candidate)
            actual = {p.relative_to(stage).as_posix(): sha(p.read_bytes())
                      for p in stage.rglob("*.py")}
            self.assertEqual(set(actual), set(inventory))
            self.assertEqual({p for p in actual if actual[p] != inventory[p]}, EXPECTED_PATHS)
            # Child process gets no trading credentials from its parent; this is
            # solely a disposable source-tree unittest run, not a release builder.
            code = ("import sys,unittest;sys.path.insert(0,'.');"
                    "suite=unittest.defaultTestLoader.discover('tests');"
                    "result=unittest.TextTestRunner(verbosity=1).run(suite);"
                    "raise SystemExit(not result.wasSuccessful())")
            result = subprocess.run([sys.executable, "-I", "-B", "-c", code],
                                    cwd=stage, env={"PATH": os.defpath},
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            print("Independent Gold overlay regression:", result.stderr.splitlines()[-3:])

if __name__ == "__main__":
    unittest.main()
