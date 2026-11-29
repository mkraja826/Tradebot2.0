"""Immutable approval intents. No execution or approval-granting API."""
import hashlib
import json
import re
import secrets
import time

TTL = 300
TARGET = ("mkraja826/Tradebot2.0", "isolated-test", "dry-run")

def check_target(intent):
    if intent.get('version') != 2 or tuple(intent.get(k) for k in ('repository','environment','mode')) != TARGET:
        raise ValueError('target denied')
DOMAIN = b"recover-admin-intent-v2\x00"

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS admin_intents (
        request_id TEXT PRIMARY KEY,
        operator TEXT NOT NULL,
        payload TEXT NOT NULL,
        digest TEXT NOT NULL,
        expires INTEGER NOT NULL,
        created INTEGER NOT NULL
    )""")
    db.commit()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)

def digest(payload):
    return hashlib.sha256(DOMAIN + payload.encode("ascii")).hexdigest()

def create(db, policy, operator, action, parameters):
    """Trusted server caller only; policy is administrator-owned."""
    if not isinstance(operator, str) or operator not in policy["operators"]:
        raise ValueError("operator denied")
    if action != "deploy_version" or action not in policy["allowed_actions"]:
        raise ValueError("action denied")
    if type(parameters) is not dict or set(parameters) != {"commit_sha"}:
        raise ValueError("invalid parameters")
    sha = parameters["commit_sha"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("exact commit required")
    now = int(time.time())
    request_id = secrets.token_hex(32)
    intent = {"version": 2, "repository": TARGET[0], "environment": TARGET[1], "mode": TARGET[2], "request_id": request_id, "operator": operator,
              "action": action, "parameters": {"commit_sha": sha},
              "created": now, "expires": now + TTL}
    payload = canonical(intent)
    fingerprint = digest(payload)
    with db:
        db.execute("INSERT INTO admin_intents VALUES (?,?,?,?,?,?)",
                   (request_id, operator, payload, fingerprint, now + TTL, now))
    return request_id, fingerprint

def load(db, request_id, operator):
    row = db.execute(
        "SELECT operator,payload,digest,expires,created FROM admin_intents WHERE request_id=?",
        (request_id,)).fetchone()
    if row is None or row[0] != operator:
        raise ValueError("intent unavailable")
    owner, payload, fingerprint, expires, created = row
    now = int(time.time())
    if not created <= now < expires or expires - created != TTL:
        raise ValueError("intent expired")
    if not secrets.compare_digest(digest(payload), fingerprint):
        raise ValueError("intent corrupted")
    intent = json.loads(payload)
    check_target(intent)
    if (intent["operator"], intent["request_id"], intent["expires"], intent["created"]) != (owner, request_id, expires, created):
        raise ValueError("intent mismatch")
    return intent, fingerprint
