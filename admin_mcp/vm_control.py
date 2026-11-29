"""Fixed-target Admin release controller. Only accepts the connector service identity."""
import json
import os
import pwd
import socket
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

import approval_execution
import approval_intent
from approval_activation_guard import activation_lock, sync_directory
from approval_release_startup import read_config
from approval_rollback_authorization import consume
from approval_rollback_ipc import protected_call, submit
import vm_release as release


def serving_revision():
    """Open a fresh session through the same socket as the tunnel."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(8)
        sock.connect("/run/recover-admin-v2.sock")
        with sock.makefile("rwb", buffering=0) as stream:
            def rpc(method, params, number=None):
                msg = {"jsonrpc":"2.0", "method":method, "params":params}
                if number is not None:
                    msg["id"] = number
                stream.write(json.dumps(msg).encode() + b"\n")
                if number is not None:
                    reply = json.loads(stream.readline(65537))
                    if reply.get("id") != number or "result" not in reply:
                        raise RuntimeError("MCP health response mismatch")
                    return reply["result"]
            rpc("initialize", {"protocolVersion":"2024-11-05", "capabilities":{},
                               "clientInfo":{"name":"release-check","version":"1"}}, 1)
            rpc("notifications/initialized", {})
            result = rpc("tools/call", {"name":"connector_revision","arguments":{}}, 2)
            return json.loads(result["content"][0]["text"])["commit"]


class Controller:
    def __init__(self, policy, operator, connect, peer):
        self.policy, self.operator, self.connect, self.peer = policy, operator, connect, peer

    def request(self, action, target, source):
        release.verify(target)
        release.revision(source)
        if release.active() != source or action not in ("upgrade_admin", "rollback_version"):
            raise ValueError("invalid source or action")
        params = {"commit_sha":target, "from_commit":source, "root":str(release.ROOT)}
        if action == "rollback_version":
            result = protected_call(*self.peer, dict(op="request", operator=self.operator,
                                    root=params["root"], source=source, target=target))
            rid, fp = result["request_id"], result["fingerprint"]
        else:
            with closing(self.connect()) as db:
                rid, fp = approval_intent.create(db, self.policy, self.operator, action, params)
        return {"request_id":rid, "fingerprint":fp,
                "approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid}

    def status(self, commit):
        release.verify(commit)
        return {"commit_sha":commit, "active":release.active() == commit,
                "healthy":serving_revision() == commit, "environment":approval_intent.VM_ENV}

    def execute(self, rid, fp, action):
        rollback = action == "rollback_version"
        if action not in self.policy["allowed_actions"] or not (rollback or action == "upgrade_admin"):
            raise PermissionError("action denied")
        binding = dict(operator=self.operator, request_id=rid, fingerprint=fp)
        with activation_lock(release.ROOT), closing(self.connect()) as db:
            if rollback:
                result = protected_call(*self.peer, dict(op="inspect", **binding))
                params, actual = result["parameters"], result["fingerprint"]
            else:
                intent, actual = approval_intent.load(db, rid, self.operator)
                if intent["action"] != action or intent["environment"] != approval_intent.VM_ENV:
                    raise PermissionError("scope mismatch")
                params = intent["parameters"]
            source, target = params["from_commit"], params["commit_sha"]
            if params["root"] != str(release.ROOT) or source != release.active() or actual != fp:
                raise PermissionError("release binding mismatch")
            _, old = release.verify(source)
            _, new = release.verify(target)
            if (rollback and new >= old) or (not rollback and new <= old):
                raise PermissionError("release sequence mismatch")
            if rollback:
                key = release.trusted(release.KEYS / "rollback.pub").read_bytes()
                if key == release.trusted(release.KEYS / "release.pub").read_bytes():
                    raise PermissionError("independent signer required")
                auth, sig = submit(*self.peer, self.operator, rid, fp, key,
                                   str(release.ROOT), source, target, protected=True)
            else:
                approval_execution.claim(db, self.policy, self.operator, rid, fp, target,
                                         activation_root=str(release.ROOT), source=source)
            def record(value):
                if rollback:
                    result = protected_call(*self.peer, dict(op="outcome", outcome=value, **binding))
                    if result != {"status":"recorded"}:
                        raise RuntimeError("rollback outcome unconfirmed")
                else:
                    approval_execution.record_outcome(db, rid, value)
            try:
                if rollback:
                    consume(release.ROOT, source, target, auth, sig, key)
                pending = release.ROOT / "pending"
                with pending.open("w") as stream:
                    stream.write(target+"\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(pending, 0o644)
                os.replace(pending, release.ROOT / "current")
                sync_directory(release.ROOT)
                if serving_revision() != target:
                    raise RuntimeError("fresh MCP session failed revision check")
            except Exception:
                record("unknown")
                raise
            record("succeeded")
            return {"status":"succeeded", "commit_sha":target, "environment":approval_intent.VM_ENV}


def main():
    import sys
    cfg = read_config("/etc/recover-admin-v2/control.json")
    peer = ("/run/recover-rollback/signer.sock", pwd.getpwnam("recover-rollback").pw_uid)
    if os.geteuid() != pwd.getpwnam("recover-approval").pw_uid or os.geteuid() in (0,peer[1]):
        raise PermissionError("wrong control identity")
    with socket.socket(fileno=os.dup(0)) as channel:
        creds = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if struct.unpack("3i", creds)[1] != pwd.getpwnam("tb2-admin").pw_uid:
            raise PermissionError("wrong connector identity")
        channel.settimeout(8)
        with channel.makefile("rb") as reader:
            method, args = json.loads(reader.readline(8193))
        try:
            manager = Controller(cfg["policy"], cfg["operator"],
                lambda: sqlite3.connect(Path(cfg["approval_database"]).as_uri()+"?mode=rw", uri=True),
                peer)
            operations = {"request":manager.request, "execute":manager.execute, "status":manager.status}
            response = {"result":operations[method](*args)}
        except Exception as error:
            print("release control:", type(error).__name__, file=sys.stderr)
            response = {"error":"release request failed"}
        channel.sendall(json.dumps(response).encode()+b"\n")


if __name__ == "__main__":
    main()
