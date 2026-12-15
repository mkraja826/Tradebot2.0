"""Console-only independent rollback passkey enrollment.

The browser receives public registration options and returns a WebAuthn
registration response. It never opens the signer database or issues a
signer token. Only an independently authenticated VM console administrator
can invoke this CLI. Keep the existing signing key and policies unchanged.
"""
import argparse
import base64
import hashlib
import json
import os
import pwd
import re
import sys
from pathlib import Path

from approval_rollback_service import protected, protected_read, protected_database
from enrollment_controller import begin, finish, check_scope
from enrollment_store import initialize_enrollment
from vm_release import trusted

STATE = Path("/var/lib/recover-rollback")
POLICY = Path("/etc/recover-rollback/policy.json")
CONTROL = Path("/etc/recover-admin-v2/control.json")
HOST = "tradingbot.micirql.com"
MAX_RESPONSE = 65536

def encode(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

def decode(value):
    if type(value) is not str or not re.fullmatch("[A-Za-z0-9_-]{43}", value):
        raise ValueError("invalid challenge encoding")
    raw = base64.urlsafe_b64decode(value + "=")
    if len(raw) != 32 or encode(raw) != value:
        raise ValueError("invalid challenge")
    return raw

def options(db, policy, operator):
    check_scope(operator, policy)
    if "rollback_version" not in policy["allowed_actions"]:
        raise PermissionError("rollback enrollment not authorized by signer policy")
    initialize_enrollment(db)
    challenge = begin(db, operator, policy)
    # Different user handle from main approval enrollment prevents passkey
    # providers from treating this credential as the same account.
    handle = hashlib.sha256(b"recover-independent-rollback-v1\\0" + operator.encode()).digest()
    return {"version": 1, "purpose": "independent_rollback_enrollment",
            "challenge": encode(challenge), "rp": {"id": HOST, "name": "Recover Trading"},
            "user": {"id": encode(handle), "name": "rollback:" + operator,
                     "displayName": "Recover Trading — independent rollback"}}

def complete(db, policy, operator, value):
    check_scope(operator, policy)
    if "rollback_version" not in policy["allowed_actions"]:
        raise PermissionError("rollback enrollment not authorized by signer policy")
    if type(value) is not dict or set(value) != {"challenge", "response"}:
        raise ValueError("invalid registration result")
    response = value["response"]
    if type(response) is not dict:
        raise ValueError("invalid registration response")
    # Never reuse a main approval public credential. A genuinely newly
    # registered passkey must present a distinct credential ID.
    from webauthn.helpers import parse_registration_credential_json
    raw = json.dumps(response, ensure_ascii=True, allow_nan=False)
    if not 0 < len(raw) <= MAX_RESPONSE:
        raise ValueError("bounded registration response required")
    credential = parse_registration_credential_json(raw)
    # Caller supplies the already verified main registry IDs as read-only data.
    if credential.raw_id in policy.get("_main_credential_ids", ()):
        raise PermissionError("independent rollback credential required")
    return finish(db, operator, policy, decode(value["challenge"]), raw)

def main_credential_ids(cfg, operator):
    import sqlite3
    from contextlib import closing
    database = Path(cfg["approval_database"])
    if database != Path("/var/lib/recover-approval/passkeys.sqlite") or database.resolve() != database:
        raise PermissionError("unexpected approval registry")
    approval = pwd.getpwnam("recover-approval")
    protected(database, approval.pw_uid, 0o600)
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
        db.execute("PRAGMA query_only=ON")
        return frozenset(row[0] for row in db.execute("SELECT id FROM credentials WHERE operator=?", (operator,)))

def read_result():
    # Read from the local terminal, not a command-line argument, MCP input,
    # HTTP handler, environment variable, or untrusted file.
    if not sys.stdin.isatty():
        raise PermissionError("interactive terminal required")
    line = sys.stdin.readline(MAX_RESPONSE + 1024)
    if not line.endswith("\n") or len(line) > MAX_RESPONSE + 1000:
        raise ValueError("bounded one-line registration result required")
    return json.loads(line)

def main():
    if os.geteuid() != 0 or not sys.stdin.isatty() or not sys.stdout.isatty():
        raise PermissionError("independently authenticated root console required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("begin", "complete"))
    args = parser.parse_args()
    cfg = json.loads(trusted(CONTROL).read_bytes())
    operator = cfg["operator"]
    policy = json.loads(protected_read(POLICY, 0, 0o644, 65536))
    check_scope(operator, policy)
    if operator not in cfg["policy"]["operators"]:
        raise PermissionError("operator is not configured for main approval")
    if args.operation == "complete":
        policy["_main_credential_ids"] = main_credential_ids(cfg, operator)
        print("Paste the one-line browser registration result directly here, then Enter:", flush=True)
        result = read_result()
    signer = pwd.getpwnam("recover-rollback")
    if signer.pw_uid <= 0 or signer.pw_uid == pwd.getpwnam("recover-approval").pw_uid:
        raise PermissionError("distinct signer required")
    protected(STATE, signer.pw_uid, 0o700, True)
    protected(STATE / "approvals.sqlite", signer.pw_uid, 0o600)
    os.umask(0o077)
    os.setgroups([])
    os.setgid(signer.pw_gid)
    os.setuid(signer.pw_uid)
    with protected_database(STATE, signer.pw_uid) as db:
        if args.operation == "begin":
            print(json.dumps(options(db, policy, operator), separators=(",", ":")))
        else:
            complete(db, policy, operator, result)
            print("Independent rollback credential registered. No release approved or installed.")

if __name__ == "__main__":
    main()
