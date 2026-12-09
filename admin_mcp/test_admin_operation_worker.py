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
        self.worker = Worker({"restart_units":[], "snapshots":[], "dependencies":{}}, self.root,
                             reader_gid=os.getgid() if os.name=='posix' else None)

    def test_dirty_source_is_not_commit_bound_test_evidence(self):
        source={"commit":"a"*40,"status":" M example.py","files":{}}
        with mock.patch.object(self.worker,"tree",return_value=source), \
             mock.patch("admin_operation_worker.run") as run:
            args={"profile":"admin"}
            plan=self.worker.plan("run_test_profile",args)
            result=self.worker.execute("run_test_profile",args,plan["plan_digest"])
        self.assertEqual(result["reason"],"test_source_not_clean")
        self.assertFalse(result["test_report_validated"])
        run.assert_not_called()

    def test_incomplete_admin_suite_does_not_execute(self):
        from admin_operation_worker import _ADMIN_REQUIRED_TESTS
        files={name:"a"*64 for name in _ADMIN_REQUIRED_TESTS}
        files.pop("admin_mcp/test_consolidated_staging.py")
        source={"commit":"a"*40,"status":"","files":files}
        with mock.patch.object(self.worker,"tree",return_value=source), \
             mock.patch("admin_operation_worker.run") as run:
            args={"profile":"admin"}
            plan=self.worker.plan("run_test_profile",args)
            result=self.worker.execute("run_test_profile",args,plan["plan_digest"])
        self.assertEqual(result["reason"],"required_admin_test_sources_missing")
        run.assert_not_called()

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

    @unittest.skipUnless(os.name=="posix","actual Linux Git checkout verification")
    def test_sync_success_requires_exact_commit_in_actual_standalone_checkout(self):
        source=self.root/'source';source.mkdir();remote=self.root/'remote';remote.mkdir()
        def git(directory,*args):
            return subprocess.check_output(['/usr/bin/git','-C',str(directory),*args],stderr=subprocess.DEVNULL)
        for directory in (source,remote):
            git(directory,'init','--quiet');(directory/'example.py').write_text('value=1\n')
            git(directory,'add','.');git(directory,'-c','user.name=Test','-c','user.email=test@invalid.example','commit','-qm','baseline')
        old=git(source,'rev-parse','HEAD').decode().strip()
        (remote/'example.py').write_text('value=2\n');git(remote,'add','.')
        git(remote,'-c','user.name=Test','-c','user.email=test@invalid.example','commit','-qm','target')
        target=git(remote,'rev-parse','HEAD').decode().strip();real=self.worker.git
        def transport(*args,input=None):
            if args[:2]==('ls-remote','--heads'):
                return (target+'\trefs/heads/reviewed\n').encode()
            if 'fetch' in args:
                # Only this isolated test substitutes its private local remote.
                # Production keeps file transport disabled and a fixed HTTPS repo.
                return git(source,'-c','protocol.file.allow=always','fetch','--no-tags',remote.as_uri(),target)
            return real(*args,input=input)
        with mock.patch.object(self.worker,'git',side_effect=transport):
            plan=self.worker.plan('sync_source',{'commit_sha':target})
            result=self.worker.execute('sync_source',{'commit_sha':target},plan['plan_digest'])
        self.assertTrue(result['checkout_verified']);self.assertEqual(result['commit_sha'],target)
        self.assertEqual(git(source,'rev-parse','HEAD').decode().strip(),target)

        self.assertNotEqual(old,target)
        git(source,'checkout','--detach',old)
        def ineffective_checkout(*args,input=None):
            if args[:2]==('checkout','--detach'):return b''
            return transport(*args,input=input)
        with mock.patch.object(self.worker,'git',side_effect=ineffective_checkout):
            plan=self.worker.plan('sync_source',{'commit_sha':target})
            with self.assertRaisesRegex(RuntimeError,'postcondition'):
                self.worker.execute('sync_source',{'commit_sha':target},plan['plan_digest'])
        self.assertEqual(git(source,'rev-parse','HEAD').decode().strip(),old)
        with mock.patch.object(self.worker,'git',side_effect=transport):
            arguments=dict(branch='reviewed',commit_sha=target)
            plan=self.worker.plan('switch_source_branch',arguments)
            result=self.worker.execute('switch_source_branch',arguments,plan['plan_digest'])
        self.assertTrue(result['checkout_verified'])
        self.assertEqual(git(source,'symbolic-ref','--short','HEAD').decode().strip(),'reviewed')
        self.assertEqual(git(source,'rev-parse','HEAD').decode().strip(),target)

    @unittest.skipUnless(os.name=='posix','Linux connector group permissions')
    def test_connector_permission_postcondition_rejects_unreadable_or_unsafe_git_objects(self):
        source=self.root/'source';source.mkdir(mode=0o750)
        git=source/'.git';git.mkdir(mode=0o750)
        obj=git/'object';obj.write_bytes(b'fixture');obj.chmod(0o640)
        self.worker.verify_reader_access()
        for mode in (0o600,0o660,0o646):
            with self.subTest(mode=mode):
                obj.chmod(mode)
                with self.assertRaises(PermissionError):self.worker.verify_reader_access()
        obj.chmod(0o640)
        with mock.patch.object(self.worker,'reader_gid',os.getgid()+1):
            with self.assertRaises(PermissionError):self.worker.verify_reader_access()
        obj.unlink();obj.symlink_to(source/'outside')
        with self.assertRaises(PermissionError):self.worker.verify_reader_access()


if __name__ == "__main__": unittest.main()
