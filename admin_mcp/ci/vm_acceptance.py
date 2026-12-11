"""Hosted disposable runner only, with a software authenticator and ephemeral signing keys."""
import json
import os
import pwd
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
import approval_execution
import approval_web
from approval_intent import VM_ROOT
from build_vm_connector import build
from test_approval_http import HttpTests
from vm_release import DOMAIN, verify

BASE = Path("/opt/recover-admin-v2")
STATE = Path("/var/lib/recover-admin-v2")
SIGNER = Path("/var/lib/recover-rollback")
KEYS = Path("/etc/recover-admin-v2")
ROLL = Path("/etc/recover-rollback")
APPROVAL = STATE / "approvals/approvals.sqlite"


def fixture():
    http = HttpTests("test_review")
    http.setUp()
    http.f.policy["allowed_actions"] = ["initialize_admin", "upgrade_admin", "rollback_version", "admin_operation"]
    return http


def setup(repo, baseline, target, work):
    os.umask(0o022)
    http = fixture()
    try:
        # Hosted runner /opt can be writable by the runner group. Protect the
        # ancestor explicitly on this disposable host, not in the verifier.
        Path("/opt").chmod(0o755)
        BASE.chmod(0o755)
        for directory in (BASE/"releases", KEYS, ROLL, SIGNER, STATE):
            directory.mkdir(mode=0o755)
        for name, user, mode in (("control","recover-approval",0o755),
                                 ("approvals","recover-approval",0o700), ("requests","tb2-admin",0o700)):
            path = STATE/name
            path.mkdir(mode=mode)
            shutil.chown(path, user, user)
        releasekey, rollbackkey = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        for name, key in (("release.pub",releasekey),("rollback.pub",rollbackkey)):
            (KEYS/name).write_bytes(key.public_key().public_bytes_raw())
        for seq, sha in enumerate((baseline,target), 1):
            out = BASE/"releases"/sha
            build(repo, sha, seq, out)
            (out/"manifest.sig").write_bytes(releasekey.sign(DOMAIN+(out/"manifest.json").read_bytes()))
            (out/"manifest.sig").chmod(0o644)
            assert verify(sha)[1] == seq
        # The fixture copies committed bootstrap code before first activation.
        # Current launcher verification also requires its provenance marker,
        # including for the legacy V2 flow exercised here. Both fixture refs
        # have the same tree; neither is published as a V3 runtime candidate.
        (BASE/'bootstrap/BUILD-REVISION.json').write_text(json.dumps(
            {'commit':baseline,'source':'committed_git_objects'}))
        (BASE/'bootstrap/BUILD-REVISION.json').chmod(0o644)
        policy = http.f.policy
        (KEYS/"control.json").write_text(json.dumps({"operator":"alice","policy":policy,
                                                     "approval_database":str(APPROVAL)}))
        (ROLL/"policy.json").write_text(json.dumps(policy))
        assert not (STATE/"control/current").exists(), "first activation must start without a baseline"
        (SIGNER/"signing.key").write_bytes(rollbackkey.private_bytes_raw())
        SIGNER.chmod(0o700)
        shutil.chown(SIGNER,"recover-rollback","recover-rollback")
        for path, user in ((APPROVAL,"recover-approval"),(SIGNER/"approvals.sqlite","recover-rollback")):
            with sqlite3.connect(http.path) as src, sqlite3.connect(path) as dst:
                src.backup(dst)
                approval_execution.initialize(dst)
            path.chmod(0o600)
            shutil.chown(path,user,user)
        (SIGNER/"signing.key").chmod(0o600)
        shutil.chown(SIGNER/"signing.key","recover-rollback","recover-rollback")
        work.write_bytes(http.f.key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                                 serialization.NoEncryption()))
        work.chmod(0o600)
        shutil.chown(work,"recover-approval","recover-approval")
    finally:
        http.doCleanups()


def call(name, arguments):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(30)
        sock.connect("/run/recover-admin-v2.sock")
        with sock.makefile("rwb", buffering=0) as f:
            def send(method, params, ident=None):
                msg = {"method":method, "jsonrpc":"2.0", "params":params}
                if ident:
                    msg["id"] = ident
                f.write(json.dumps(msg).encode()+b"\n")
                if ident:
                    data = json.loads(f.readline(262145))
                    assert data["id"] == ident, data
                    return data["result"]
            send("initialize", {"protocolVersion":"2024-11-05", "capabilities":{},
                 "clientInfo":{"name":"vm-acceptance","version":"1"}}, 1)
            send("notifications/initialized", {})
            result = send("tools/call", {"name":name,"arguments":arguments}, 2)
            if result.get("isError"):
                raise RuntimeError("MCP tool rejected the call")
            return json.loads(result["content"][0]["text"])


def check(baseline, target, key):
    import jwt
    http = fixture()
    try:
        http.f.key = serialization.load_pem_private_key(key.read_bytes(), password=None)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(http.key.public_key()))
        jwk.update(kid="test",alg="RS256")
        http.app = approval_web.application(lambda:sqlite3.connect(APPROVAL),http.f.policy,
            {"issuer":http.issuer,"audience":http.aud,"allowed_subjects":["alice"]},{"keys":[jwk]},
            rollback_peer=("/run/recover-rollback/signer.sock",pwd.getpwnam("recover-rollback").pw_uid))
        for count, (source, dest, action) in enumerate(((baseline,target,"upgrade_admin"),
                                                      (target,baseline,"rollback_version")), 2):
            req = call("request_release", {"action":action,"from_commit":source,"commit_sha":dest})
            binding = {k:req[k] for k in ("request_id","fingerprint")}
            execute = dict(binding, action=action)
            def denied():
                try:
                    call("execute_release", execute)
                except RuntimeError:
                    return
                raise AssertionError("execution unexpectedly succeeded")
            denied()
            status, review, _ = http.call("review", {"request_id":binding["request_id"]})
            assert status == 200 and review["fingerprint"] == binding["fingerprint"], review
            assert review["intent"]["environment"] == "recover-admin-vm"
            assert review["intent"]["parameters"] == {"root":VM_ROOT,"from_commit":source,"commit_sha":dest}
            status, opts, _ = http.call("options",binding)
            assert status == 200, opts
            http.f.opts = opts
            status, result, _ = http.call("complete",dict(binding,challenge=opts["challenge"],
                                                       response=http.f.assertion(count=count)))
            assert status == 200 and result["status"] == "approved", result
            assert call("execute_release",execute)["status"] == "succeeded"
            assert call("release_status",{"commit_sha":dest})["healthy"]
            assert call("connector_revision",{}) == {"commit":dest}
            denied()
            print(action, "passed: signed approval, new MCP session, replay rejection", flush=True)
    finally:
        http.doCleanups()


def approve_first(request_path, key):
    """Disposable CI authenticator only; production uses the browser passkey."""
    import jwt
    http = fixture()
    try:
        http.f.key = serialization.load_pem_private_key(key.read_bytes(), password=None)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(http.key.public_key()))
        jwk.update(kid="test", alg="RS256")
        http.app = approval_web.application(lambda:sqlite3.connect(APPROVAL), http.f.policy,
            {"issuer":http.issuer,"audience":http.aud,"allowed_subjects":["alice"]}, {"keys":[jwk]})
        request = json.loads(request_path.read_text())
        binding = {k:request[k] for k in ("request_id", "fingerprint")}
        status, review, _ = http.call("review", {"request_id":binding["request_id"]})
        assert status == 200 and review["fingerprint"] == binding["fingerprint"], review
        assert review["intent"]["action"] == "initialize_admin"
        assert review["intent"]["environment"] == "recover-admin-vm"
        assert set(review["intent"]["parameters"]) == {"root", "commit_sha"}
        status, opts, _ = http.call("options", binding)
        assert status == 200, opts
        http.f.opts = opts
        status, result, _ = http.call("complete", dict(binding, challenge=opts["challenge"],
                                                      response=http.f.assertion(count=1)))
        assert status == 200 and result["status"] == "approved", result
    finally:
        http.doCleanups()


def check_operations(key):
    import jwt
    http = fixture()
    try:
        http.f.key = serialization.load_pem_private_key(key.read_bytes(), password=None)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(http.key.public_key()))
        jwk.update(kid="test", alg="RS256")
        http.app = approval_web.application(lambda:sqlite3.connect(APPROVAL), http.f.policy,
            {"issuer":http.issuer,"audience":http.aud,"allowed_subjects":["alice"]}, {"keys":[jwk]})
        request = call("run_tests", {})
        assert request["status"] == "pending_passkey_approval", request
        binding = {k:request[k] for k in ("request_id", "fingerprint")}
        try:
            call("execute_operation", binding)
        except RuntimeError:
            pass
        else:
            raise AssertionError("unapproved operation executed")
        status, review, _ = http.call("review", {"request_id":binding["request_id"]})
        assert status == 200 and review["intent"]["action"] == "admin_operation", review
        assert review["intent"]["parameters"]["operation"] == "run_tests"
        assert review["intent"]["environment"] == "recover-admin-operations"
        status, opts, _ = http.call("options", binding)
        assert status == 200, opts
        http.f.opts = opts
        status, result, _ = http.call("complete", dict(binding, challenge=opts["challenge"],
                                                      response=http.f.assertion(count=4)))
        assert status == 200 and result["status"] == "approved", result
        result = call("execute_operation", binding)
        assert result["status"] == "succeeded" and result["execution_effect"] == "tests_executed", result
        assert call("operation_status", {"request_id":binding["request_id"]})["status"] == "succeeded"
        try:
            call("execute_operation", binding)
        except RuntimeError:
            pass
        else:
            raise AssertionError("operation approval replay executed")
        print("approved operation passed: actual isolated worker tests, passkey, durable receipt, replay rejection", flush=True)
    finally:
        http.doCleanups()


if __name__ == "__main__":
    if sys.argv[1] == "setup":
        setup(Path(sys.argv[2]), sys.argv[3], sys.argv[4], Path(sys.argv[5]))
    elif sys.argv[1] == "operations":
        check_operations(Path(sys.argv[2]))
    elif sys.argv[1] == "approve-first":
        approve_first(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        check(sys.argv[2], sys.argv[3], Path(sys.argv[4]))


