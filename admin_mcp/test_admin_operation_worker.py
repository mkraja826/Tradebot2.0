"""Isolated executor boundaries; no real service restart or package installation."""
import os
import tempfile
from pathlib import Path
import unittest
from unittest import mock
from admin_operation_worker import Worker
import subprocess


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "cache").mkdir()
        (self.root / "artifacts").mkdir()
        self.worker = Worker({"restart_units":[], "snapshots":[], "dependencies":{}}, self.root)

    def test_unprovisioned_resources_are_denied(self):
        for operation, args in (("restart_service", {"service":"sshd.service"}),
            ("database_backup", {"relative":"orders.sqlite"}),
            ("install_dependency", {"package":"example","version":"1"})):
            with self.subTest(operation=operation), self.assertRaises(PermissionError): self.worker.plan(operation, args)

    def test_configuration_and_cache_changes_invalidate_approval(self):
        before = self.worker.plan("disk_cleanup", {"profile":"operations_cache"})["plan_digest"]
        (self.root / "cache" / "old").write_text("cache")
        after = self.worker.plan("disk_cleanup", {"profile":"operations_cache"})["plan_digest"]
        self.assertNotEqual(before, after)
        self.worker.config["restart_units"].append("example.service")
        self.assertNotEqual(after, self.worker.plan("disk_cleanup", {"profile":"operations_cache"})["plan_digest"])

    @unittest.skipUnless(os.name == "posix", "Linux flock required")
    def test_cache_cleanup_is_scoped_and_approval_bound(self):
        args = {"profile":"operations_cache"}
        (self.root / "cache" / "old").write_text("cache")
        (self.root / "preserve").write_text("data")
        plan = self.worker.plan("disk_cleanup", args)
        with self.assertRaises(PermissionError): self.worker.execute("disk_cleanup", args, "0"*64)
        self.assertEqual(self.worker.execute("disk_cleanup", args, plan["plan_digest"])["status"], "succeeded")
        self.assertEqual(list((self.root / "cache").iterdir()), [])
        self.assertEqual((self.root / "preserve").read_text(), "data")

    @unittest.skipUnless(os.name == "posix", "Linux symlink required")
    def test_cache_symlink_rejected(self):
        (self.root / "cache" / "bad").symlink_to(self.root / "preserve")
        with self.assertRaises(PermissionError): self.worker.plan("disk_cleanup", {"profile":"operations_cache"})

    @unittest.skipUnless(os.name == "posix", "Linux Git executor required")
    def test_actual_patch_commit_and_filtered_source_archive(self):
        source = self.root / "source"
        source.mkdir()
        subprocess.run(["/usr/bin/git", "init", "--quiet", str(source)], check=True)
        (source / "example.py").write_text("value = 1\n")
        for argv in (("add", "."), ("-c", "user.name=Test", "-c", "user.email=test@invalid.example", "commit", "-qm", "baseline")):
            subprocess.run(["/usr/bin/git", "-C", str(source), *argv], check=True)
        patch = "diff --git a/example.py b/example.py\n--- a/example.py\n+++ b/example.py\n@@ -1 +1 @@\n-value = 1\n+value = 2\n"
        for operation, args in (("apply_patch", {"patch":patch}), ("git_commit", {"message":"approved edit"}),
                                ("create_snapshot", {"label":"review"})):
            plan = self.worker.plan(operation, args)
            result = self.worker.execute(operation, args, plan["plan_digest"])
            self.assertEqual(result["status"], "succeeded")
        self.assertEqual((source / "example.py").read_text(), "value = 2\n")
        import tarfile
        with tarfile.open(self.root / "artifacts" / result["artifact"]) as archive:
            self.assertEqual(archive.getnames(), ["example.py"])

    @unittest.skipUnless(os.name == "posix", "Linux Git executor required")
    def test_hidden_patch_and_changed_source_cannot_execute(self):
        source = self.root / "source"
        source.mkdir()
        subprocess.run(["/usr/bin/git", "init", "--quiet", str(source)], check=True)
        (source / "example.py").write_text("value = 1\n")
        for argv in (("add", "."), ("-c", "user.name=Test", "-c", "user.email=test@invalid.example", "commit", "-qm", "baseline")):
            subprocess.run(["/usr/bin/git", "-C", str(source), *argv], check=True)
        before = self.worker.plan("git_commit", {"message":"approved"})
        (source / "example.py").write_text("value = 2\n")
        with self.assertRaises(PermissionError):
            self.worker.execute("git_commit", {"message":"approved"}, before["plan_digest"])
        patch = "diff --git a/.env b/.env\nnew file mode 100644\n--- /dev/null\n+++ b/.env\n@@ -0,0 +1 @@\n+invalid=fixture\n"
        with self.assertRaises(PermissionError): self.worker.plan("apply_patch", {"patch":patch})


if __name__ == "__main__": unittest.main()
