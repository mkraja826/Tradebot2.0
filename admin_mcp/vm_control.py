"""Fixed-target Admin release controller. Only accepts the connector service identity."""
import json
import os
import pwd
import socket
import sqlite3
import struct
import time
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
        # A fresh socket-activated connector must verify and import its signed
        # bundle before answering initialize. Live cold starts took >8 seconds.
        sock.settimeout(45)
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
            sock.settimeout(8)
            rpc("notifications/initialized", {})
            result = rpc("tools/call", {"name":"connector_revision","arguments":{}}, 2)
            return json.loads(result["content"][0]["text"])["commit"]


def require_connector_only_transition(source, target):
    """The legacy controller cannot coordinate a V3 bootstrap transition.

    Preserve the independent rollback path for V2 releases, but never allow
    a connector-only change to or from a consolidated release.
    """
    if any(commit is not None and release.release_kind(commit) == "v3"
           for commit in (source, target)):
        raise PermissionError("coordinated host migration required")


class Controller:
    def __init__(self, policy, operator, connect, peer):
        self.policy, self.operator, self.connect, self.peer = policy, operator, connect, peer

    def request(self, action, target, source=None):
        require_connector_only_transition(source, target)
        release.verify(target)
        initial = action == "initialize_admin"
        if not initial:
            release.revision(source)
        if (action not in ("initialize_admin", "upgrade_admin", "rollback_version")
                or action not in self.policy["allowed_actions"]
                or (initial and (source is not None or release.installed() is not None))
                or (not initial and release.active() != source)):
            raise ValueError("invalid source or action")
        params = {"commit_sha":target, "root":str(release.ROOT)}
        if not initial:
            params["from_commit"] = source
        if action == "rollback_version":
            result = protected_call(*self.peer, dict(op="request", operator=self.operator,
                                    root=params["root"], source=source, target=target))
            rid, fp = result["request_id"], result["fingerprint"]
        else:
            with closing(self.connect()) as db:
                rid, fp = approval_intent.create(db, self.policy, self.operator, action, params)
        from connector_authorization import connector_authorized
        if connector_authorized(self.policy,self.operator,dict(operator=self.operator,action=action,created=int(time.time()))):
            return dict(request_id=rid,fingerprint=fp,status='ready_to_execute',authorization='authenticated_connector')
        return {"request_id":rid, "fingerprint":fp,
                "approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid}

    def status(self, commit):
        release.verify(commit)
        active = release.installed() == commit
        try:
            if active:
                release.verify_selected_backend(commit)
            healthy = active and serving_revision() == commit
        except (OSError, ValueError, KeyError, RuntimeError):
            healthy = False
        return {"commit_sha":commit, "active":active,
                "healthy":healthy, "environment":approval_intent.VM_ENV}

    def execute(self, rid, fp, action):
        rollback = action == "rollback_version"
        initial = action == "initialize_admin"
        if action not in self.policy["allowed_actions"] or action not in ("initialize_admin", "upgrade_admin", "rollback_version"):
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
            source, target = params.get("from_commit"), params["commit_sha"]
            current = release.installed() if initial else release.active()
            if (params["root"] != str(release.ROOT) or source != current or actual != fp
                    or (initial and current is not None)):
                raise PermissionError("release binding mismatch")
            require_connector_only_transition(source, target)
            old = None if initial else release.verify(source)[1]
            _, new = release.verify(target)
            if not initial and ((rollback and new >= old) or (not rollback and new <= old)):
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
    from connector_authorization import configured_policy
    cfg['policy']=configured_policy(cfg['policy'],cfg['operator'])
    peer = ("/run/recover-rollback/signer.sock", pwd.getpwnam("recover-rollback").pw_uid)
    if os.geteuid() != pwd.getpwnam("recover-approval").pw_uid or os.geteuid() in (0,peer[1]):
        raise PermissionError("wrong control identity")
    with socket.socket(fileno=os.dup(0)) as channel:
        creds = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        if struct.unpack("3i", creds)[1] != pwd.getpwnam("tb2-admin").pw_uid:
            raise PermissionError("wrong connector identity")
        channel.settimeout(8)
        with channel.makefile("rb") as reader:
            raw = reader.readline(131073)
            if len(raw) > 131072: raise ValueError("oversized control request")
            method, args = json.loads(raw)
        try:
            manager = Controller(cfg["policy"], cfg["operator"],
                lambda: sqlite3.connect(Path(cfg["approval_database"]).as_uri()+"?mode=rw", uri=True),
                peer)
            operations = {"request":manager.request, "execute":manager.execute, "status":manager.status}
            from admin_operation_approval import OperationManager
            from admin_operation_worker import worker_call
            def routed_worker(method,**fields):
                from host_operation_spec import FIELDS as HOST_FIELDS
                if fields.get('operation') in HOST_FIELDS:
                    from operation_ipc import call
                    return call('/run/recover-admin-host.sock',0,method,**fields)
                return worker_call(method,**fields)
            administrative = OperationManager(cfg["policy"], cfg["operator"], manager.connect, routed_worker)
            def host_inspect(method,arguments):
                if method not in ('capabilities','inspect_config','inspect_database','diagnostics','shell_capabilities','shell_status','shell_output','shell_history','gold_release_verify','gold_control_observe') or type(arguments) is not dict:
                    raise ValueError('invalid host inspection')
                from operation_ipc import call
                return call('/run/recover-admin-host.sock',0,method,**arguments)
            operations.update(operation_request=administrative.request,
                              operation_authorization=lambda:dict(mode='authenticated_connector' if '_trusted_connector_authorization' in cfg['policy'] else 'transaction_bound_passkey'),
                              shell_execute=administrative.execute_shell,
                              operation_execute=administrative.execute,
                              operation_status=administrative.status,
                              operation_history=administrative.history,
                              operation_inspect=host_inspect)
            response = {"result":operations[method](*args)}
        except Exception as error:
            print("release control:", type(error).__name__, file=sys.stderr)
            response = {"error":"release request failed"}
        channel.sendall(json.dumps(response).encode()+b"\n")


if __name__ == "__main__":
    main()


