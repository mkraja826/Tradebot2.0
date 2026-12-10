"""Dedicated unprivileged executor. Fixed handlers; no shell or broker imports."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import stat
import struct
import subprocess
import tarfile
import tempfile
import uuid
from admin_operation_spec import canonical, digest, validate

ROOT = Path("/var/lib/recover-admin-operations")
REPOSITORY = "https://github.com/mkraja826/Tradebot2.0.git"
CONFIG = Path("/etc/recover-admin-v2/operations.json")


def load_config(path=CONFIG):
    for parent in (*reversed(path.parents), path):
        info = parent.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            raise PermissionError("protected root-owned operation configuration required")
    raw = path.read_bytes()
    if len(raw) > 65536: raise ValueError("configuration too large")
    config = json.loads(raw)
    if set(config) != {"restart_units", "snapshots", "dependencies"}:
        raise ValueError("invalid operation configuration")
    if not isinstance(config["restart_units"], list) or not isinstance(config["snapshots"], list) or type(config["dependencies"]) is not dict:
        raise ValueError("invalid resource configuration")
    for unit in config["restart_units"]: validate("restart_service", {"service":unit})
    for name in config["snapshots"]: validate("database_backup", {"relative":name})
    for package, dep in config["dependencies"].items():
        if type(dep) is not dict or set(dep) != {"version", "sha256", "wheel"}:
            raise ValueError("invalid pinned dependency")
        validate("install_dependency", {"package":package, "version":dep["version"]})
        if not re.fullmatch("[0-9a-f]{64}", dep["sha256"]) or not re.fullmatch("[a-zA-Z0-9_.+-]+\\.whl", dep["wheel"]):
            raise ValueError("invalid wheel pin")
    return config


def run(argv, *, cwd=None, input=None, timeout=60):
    # Do not return raw stdout/stderr, which may contain source or test secrets.
    result = subprocess.run(argv, cwd=cwd, input=input, stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL if input is None else None,
        stderr=subprocess.PIPE, timeout=timeout, env={"PATH":"/usr/bin:/bin", "LANG":"C.UTF-8",
        "HOME":"/nonexistent", "GIT_CONFIG_NOSYSTEM":"1", "GIT_CONFIG_GLOBAL":"/dev/null",
        "GIT_TERMINAL_PROMPT":"0", "GIT_OPTIONAL_LOCKS":"0", "PYTHONNOUSERSITE":"1"})
    if len(result.stdout) > 8*1024*1024 or len(result.stderr) > 8*1024*1024:
        raise RuntimeError("operation output exceeded limit")
    return result


# The child reports counters rather than raw test output. Its result is an
# observation of an isolated test invocation, not an independent signed attestation.
_TEST_REPORT_MARKER = b"TB2_TEST_RESULT_V1:"
_TEST_PROFILES = {"unittest": "tests", "btc_v3": "btc_v2_research", "admin": "admin_mcp"}
_ADMIN_REQUIRED_TESTS = (
    "admin_mcp/test_admin.py", "admin_mcp/test_admin_operation_worker.py",
    "admin_mcp/test_admin_operations.py", "admin_mcp/test_admin_v2.py",
    "admin_mcp/test_host_operations.py", "admin_mcp/test_approval_install_preflight.py",
    "admin_mcp/test_approval_e2e.py", "admin_mcp/test_admin_v3_test_receipts.py",
    "admin_mcp/test_consolidated_package.py", "admin_mcp/test_consolidated_review.py",
    "admin_mcp/test_consolidated_rehearsal.py", "admin_mcp/test_consolidated_staging.py",
    "admin_mcp/test_consolidated_service_inventory.py", "admin_mcp/test_shell_cwd_mount.py",
)
_TEST_RUNNER = """
import io, json, sys, unittest
sys.path.insert(0, '.')
directory = sys.argv[1]
try:
    suite = unittest.defaultTestLoader.discover(directory)
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    report = dict(tests_run=result.testsRun, failures=len(result.failures),
        errors=len(result.errors), skipped=len(result.skipped),
        expected_failures=len(result.expectedFailures),
        unexpected_successes=len(result.unexpectedSuccesses))
    print('TB2_TEST_RESULT_V1:' + json.dumps(report, sort_keys=True), flush=True)
    sys.exit(0 if result.wasSuccessful() and result.testsRun > 0 else 1)
except Exception:
    sys.exit(2)
"""


def summarize_test_execution(profile, source_commit, result):
    """Validate bounded counters and process status; never return test stdout."""
    report = {"status": "failed", "execution_effect": "tests_executed",
              "profile": profile, "source_commit": source_commit,
              "exit_code": result.returncode, "test_report_validated": False,
              "reason": "test_report_unavailable"}
    try:
        lines = [line[len(_TEST_REPORT_MARKER):] for line in result.stdout.splitlines()
                 if line.startswith(_TEST_REPORT_MARKER)]
        if len(lines) != 1 or len(lines[0]) > 1024:
            return report
        counts = json.loads(lines[0])
        keys = {"tests_run", "failures", "errors", "skipped", "expected_failures", "unexpected_successes"}
        if (type(counts) is not dict or set(counts) != keys
                or any(type(value) is not int or not 0 <= value <= 1000000 for value in counts.values())
                or any(counts[key] > counts["tests_run"] for key in keys - {"tests_run"})):
            return report
        passed = (counts["tests_run"] > counts["skipped"] + counts["expected_failures"]
                  and not any(counts[key] for key in ("failures", "errors", "unexpected_successes")))
        report.update(counts=counts, test_report_validated=True,
                      reason="test_suite_passed" if passed and result.returncode == 0 else "test_suite_failed_or_empty")
        if passed and result.returncode == 0:
            report["status"] = "succeeded"
        return report
    except (ValueError, TypeError, AttributeError):
        return report


class Worker:
    def __init__(self, config, root=ROOT, *, reader_gid=None):
        self.config, self.root = config, Path(root)
        self.source = self.root / "source"
        self.reader_gid = reader_gid

    def git(self, *args, input=None):
        result = run(["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args], cwd=self.source, input=input)
        if result.returncode: raise RuntimeError("source operation failed")
        return result.stdout

    @contextmanager
    def lock(self):
        import fcntl
        fd = os.open(self.root / ".operation.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally: os.close(fd)

    def tree(self):
        if self.source.resolve() != self.source or not self.source.is_dir():
            raise ValueError("dedicated source checkout required")
        gitdir = self.source / ".git"
        if gitdir.resolve() != gitdir or not gitdir.is_dir():
            raise PermissionError("standalone checkout required")
        if Path(self.git("rev-parse","--show-toplevel").decode().strip())!=self.source:
            raise PermissionError("executor source root mismatch")
        names = self.git("ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0")
        result = {}
        total = 0
        for raw in sorted(set(names) - {b""}):
            name = raw.decode("utf-8")
            path = self.source / name
            if Path(name).is_absolute() or ".." in Path(name).parts or path.resolve() != path:
                raise PermissionError("source symlink or path escape")
            if path.name == ".env" or path.suffix in (".pem", ".key"):
                raise PermissionError("dedicated source must not contain credentials")
            if not path.exists():
                result[name] = None
                continue
            if not path.is_file(): raise ValueError("regular source files required")
            total += path.stat().st_size
            if total > 64*1024*1024 or len(result) >= 10000: raise ValueError("source snapshot too large")
            result[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"commit":self.git("rev-parse", "HEAD").decode().strip(), "files":result,
                "status":self.git("status", "--porcelain=v1", "--untracked-files=all").decode()}

    def resource(self, operation, arguments):
        if operation=='switch_source_branch':
            branch=arguments['branch'];remote=self.git('ls-remote','--heads',REPOSITORY,'refs/heads/'+branch).decode().split()
            if remote!=[arguments['commit_sha'],'refs/heads/'+branch]:raise PermissionError('requested branch head differs')
            local=run(['/usr/bin/git','rev-parse','--verify','refs/heads/'+branch],cwd=self.source)
            return dict(tree=self.tree(),remote=remote,local=local.stdout.decode().strip() if local.returncode==0 else None)
        if operation == "restart_service" and arguments["service"] not in self.config["restart_units"]:
            raise PermissionError("unit not provisioned for approved execution")
        if operation == "database_backup" and arguments["relative"] not in self.config["snapshots"]:
            raise PermissionError("snapshot not provisioned")
        if operation == "install_dependency":
            dep = self.config["dependencies"].get(arguments["package"])
            if not dep or dep["version"] != arguments["version"]: raise PermissionError("dependency not pinned")
            wheel = self.root / "wheelhouse" / dep["wheel"]
            if wheel.resolve() != wheel or hashlib.sha256(wheel.read_bytes()).hexdigest() != dep["sha256"]:
                raise PermissionError("wheel digest mismatch")
        if operation == "database_backup":
            path = Path("/var/lib/recover-mcp-snapshots") / arguments["relative"]
            if path.resolve() != path or not path.is_file(): raise PermissionError("snapshot unavailable")
            return hashlib.sha256(path.read_bytes()).hexdigest()
        if operation == "disk_cleanup":
            cache = self.root / "cache"
            return self.inventory(cache)
        return self.tree() if operation in ("sync_source", "apply_patch", "git_commit", "run_tests", "create_snapshot",'run_test_profile') else None

    def inventory(self, directory):
        if directory.resolve() != directory or not directory.is_dir(): raise ValueError("dedicated cache required")
        items = {}
        for path in directory.iterdir():
            if path.is_symlink() or not path.is_file(): raise PermissionError("cache must contain regular files only")
            if len(items) >= 1000 or path.stat().st_size > 64*1024*1024: raise ValueError("cache too large")
            items[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        return items

    def plan(self, operation, arguments):
        validate(operation, arguments)
        state = self.resource(operation, arguments)
        if operation == "apply_patch":
            names = self.git("apply", "--numstat", "-z", "--", input=arguments["patch"].encode())
            for entry in names.split(b"\0"):
                if not entry: continue
                name = entry.split(b"\t", 2)[-1].decode()
                path = Path(name)
                if (path.is_absolute() or any(p.startswith(".") or p == ".." for p in path.parts)
                        or any(ord(c) < 32 for c in name) or path.suffix in (".key", ".pem")):
                    raise PermissionError("patch cannot target private or hidden paths")
            self.git("apply", "--check", "--", input=arguments["patch"].encode())
        return {"plan_digest":digest({"operation":operation, "arguments":arguments,
                                       "configuration":self.config, "state":state})}

    def verify_reader_access(self):
        # Preserve the production checkout repair: worker success must also mean
        # the separate connector identity can read the actual checkout and Git
        # objects. This is verification, not a permission-changing workaround.
        import grp
        gid = self.reader_gid if self.reader_gid is not None else grp.getgrnam('tb2-admin').gr_gid
        checked = 0
        for parent, directories, files in os.walk(self.source, followlinks=False):
            for path in [Path(parent), *(Path(parent)/name for name in directories+files)]:
                info = path.lstat()
                required = 0o050 if stat.S_ISDIR(info.st_mode) else 0o040
                if (stat.S_ISLNK(info.st_mode) or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
                        or info.st_gid != gid or info.st_mode & required != required or info.st_mode & 0o022):
                    raise PermissionError('source reader permissions postcondition failed')
                checked += 1
                if checked > 100000: raise ValueError('checkout permission inventory too large')
        if not checked: raise PermissionError('source reader inventory unavailable')

    def execute(self, operation, arguments, plan_digest):
        with self.lock():
            if self.plan(operation, arguments)["plan_digest"] != plan_digest:
                raise PermissionError("operation resources changed; new approval required")
            artifact = None
            if operation == "apply_patch":
                raw = arguments["patch"].encode()
                # git refuses traversal/absolute paths; no --unsafe-paths or shell.
                self.git("apply", "--check", "--", input=raw)
                self.git("apply", "--", input=raw)
            elif operation == "git_commit":
                self.git("add", "--all", "--", ".")
                self.git("-c", "user.name=Recover approved administrator", "-c", "user.email=admin@invalid.example",
                         "commit", "--no-gpg-sign", "-m", arguments["message"])
            elif operation in ("sync_source",'switch_source_branch'):
                if self.git("status", "--porcelain=v1","--untracked-files=all").strip(): raise PermissionError("source must be clean")
                self.git("-c", "protocol.file.allow=never", "fetch", "--no-tags", REPOSITORY, arguments["commit_sha"])
                expected=arguments["commit_sha"]
                if self.git("rev-parse","--verify",expected+"^{commit}").decode().strip()!=expected:
                    raise RuntimeError("requested source commit was not fetched")
                if operation=='switch_source_branch':self.git('checkout','-B',arguments['branch'],expected)
                else:self.git("checkout", "--detach", arguments["commit_sha"])
                verified=self.tree()
                if verified["commit"]!=expected or verified["status"].strip():
                    raise RuntimeError("source checkout postcondition failed")
                if operation=='switch_source_branch' and self.git('symbolic-ref','--short','HEAD').decode().strip()!=arguments['branch']:
                    raise RuntimeError('source branch postcondition failed')
                self.verify_reader_access()
                return {"status":"succeeded","execution_effect":"source_synchronized",
                        "commit_sha":expected,"checkout_verified":True,"reader_permissions_verified":True,
                        "tracked_file_count":len(verified["files"]),"tree_digest":digest(verified)}
            elif operation in ("run_tests",'run_test_profile'):
                profile = arguments.get("profile", "unittest")
                source = self.tree()
                revision = source["commit"]
                # A commit-bound receipt must not describe a modified checkout.
                if source["status"]:
                    return {"status": "failed", "execution_effect": "none",
                            "profile": profile, "source_commit": revision,
                            "reason": "test_source_not_clean",
                            "test_report_validated": False}
                # A missing regression suite must not silently turn into an empty pass.
                if profile == "admin" and any(not source["files"].get(p) for p in _ADMIN_REQUIRED_TESTS):
                    return {"status": "failed", "execution_effect": "none",
                            "profile": profile, "source_commit": revision,
                            "reason": "required_admin_test_sources_missing",
                            "test_report_validated": False}
                try:
                    result = run([str(self.root / "venv/bin/python"), "-I", "-B", "-c", _TEST_RUNNER,
                                  _TEST_PROFILES[profile]], cwd=self.source, timeout=180)
                except subprocess.TimeoutExpired:
                    return {"status": "failed", "execution_effect": "tests_execution_unconfirmed",
                            "profile": profile, "source_commit": revision,
                            "reason": "test_timeout", "test_report_validated": False}
                receipt = summarize_test_execution(profile, revision, result)
                if self.tree() != source:
                    receipt.update(status="failed", reason="test_source_changed", test_report_validated=False)
                return receipt
            elif operation == "restart_service":
                result = run(["/usr/bin/systemctl", "restart", "--", arguments["service"]], timeout=30)
                health = run(["/usr/bin/systemctl", "is-active", "--quiet", "--", arguments["service"]])
                return {"status":"succeeded" if not result.returncode and not health.returncode else "failed",
                        "execution_effect":"service_restart_attempted"}
            elif operation == "database_backup":
                artifact = self.artifact(".sqlite")
                source = Path("/var/lib/recover-mcp-snapshots") / arguments["relative"]
                from contextlib import closing
                with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src, closing(sqlite3.connect(artifact)) as dst:
                    src.backup(dst)
                artifact.chmod(0o600)
            elif operation == "create_snapshot":
                artifact = self.artifact(".tar.gz")
                with tarfile.open(artifact, "x:gz") as archive:
                    for name, checksum in self.tree()["files"].items():
                        if checksum is None or re.search(r"secret|credential|token|password|private|(^|/)\\.", name, re.I): continue
                        path = self.source / name
                        if path.suffix not in (".py", ".md", ".toml", ".js", ".ts", ".tsx", ".css", ".html"): continue
                        raw = path.read_bytes()
                        info = tarfile.TarInfo(name)
                        info.size, info.mode = len(raw), 0o600
                        archive.addfile(info, io.BytesIO(raw))
                artifact.chmod(0o600)
            elif operation == "disk_cleanup":
                cache = self.root / "cache"
                for name in self.inventory(cache): (cache / name).unlink()
            elif operation == "install_dependency":
                dep = self.config["dependencies"][arguments["package"]]
                with tempfile.TemporaryDirectory(dir=self.root / "cache") as directory:
                    requirement = Path(directory) / "requirements.txt"
                    wheel = self.root / "wheelhouse" / dep["wheel"]
                    requirement.write_text(arguments["package"]+" @ "+wheel.as_uri()+" --hash=sha256:"+dep["sha256"]+"\n")
                    result = run([str(self.root / "venv/bin/python"), "-I", "-m", "pip", "install", "--no-index",
                                  "--no-deps", "--require-hashes", "-r", str(requirement)], timeout=120)
                    if result.returncode: return {"status":"failed", "execution_effect":"dependency_install_attempted"}
            else: raise ValueError("unsupported handler")
            result = {"status":"succeeded", "execution_effect":operation}
            if artifact is not None:
                result.update(artifact=artifact.name, sha256=hashlib.sha256(artifact.read_bytes()).hexdigest())
            return result

    def artifact(self, suffix):
        parent = self.root / "artifacts"
        if parent.resolve() != parent or not parent.is_dir(): raise PermissionError("artifact directory unavailable")
        return parent / (uuid.uuid4().hex + suffix)


def worker_call(method, **fields):
    from approval_rollback_ipc import send
    import pwd
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(240)
        channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        channel.connect("/run/recover-admin-operations.sock")
        send(channel, dict(method=method, **fields), 131072)
        channel.settimeout(240)
        # A systemd-accepted socket's SO_PEERCRED names the listener, not the
        # worker. Verify kernel-supplied credentials on every response chunk.
        expected = pwd.getpwnam("recover-operations").pw_uid
        raw = bytearray()
        while b"\n" not in raw:
            data, ancillary, flags, _ = channel.recvmsg(8193-len(raw), socket.CMSG_SPACE(struct.calcsize("3i")))
            if not data or flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
                raise PermissionError("incomplete executor response")
            credentials = [struct.unpack("3i", value) for level, kind, value in ancillary
                           if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS]
            if len(credentials) != 1 or credentials[0][1] != expected:
                raise PermissionError("wrong executor response identity")
            raw.extend(data)
            if len(raw) > 8192: raise ValueError("oversized executor response")
        result = json.loads(raw)
    if "result" not in result: raise RuntimeError("administrative worker unavailable or denied")
    return result["result"]


def main():
    import pwd
    config = load_config()
    if os.geteuid() != pwd.getpwnam("recover-operations").pw_uid or os.geteuid() == 0:
        raise PermissionError("dedicated executor identity required")
    with socket.socket(fileno=os.dup(0)) as channel:
        creds = struct.unpack("3i", channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
        if creds[1] != pwd.getpwnam("recover-approval").pw_uid: raise PermissionError("wrong controller identity")
        from approval_rollback_ipc import read
        try:
            request = read(channel, 131072)
            method = request.pop("method")
            if method not in ("plan", "execute"): raise ValueError("invalid worker method")
            result = getattr(Worker(config), method)(**request)
            response = {"result":result}
        except Exception:
            response = {"error":"administrative operation failed or unconfirmed"}
        channel.sendall(json.dumps(response).encode()+b"\n")


if __name__ == "__main__": main()
