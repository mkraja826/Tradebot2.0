"""Offline WebAuthn assertion verification; never executes an action."""
import hashlib
import secrets
import time
from webauthn import verify_authentication_response
from webauthn.helpers import parse_authentication_credential_json
from approval_intent import load

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS admin_assertion_challenges (
        request_id TEXT PRIMARY KEY, operator TEXT NOT NULL,
        fingerprint TEXT NOT NULL, challenge BLOB NOT NULL UNIQUE,
        expires INTEGER NOT NULL)""")
    db.commit()

def scope(policy, operator):
    if operator not in policy["operators"]:
        raise PermissionError("operator denied")

def begin(db, policy, operator, request_id):
    """Caller must derive operator from verified ingress, never request body."""
    scope(policy, operator)
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent, fingerprint = load(db, request_id, operator)
        if intent["action"] not in policy["allowed_actions"]:
            raise PermissionError("action denied")
        ids = [r[0] for r in db.execute(
            "SELECT id FROM credentials WHERE operator=?", (operator,))]
        if not ids:
            raise ValueError("no registered credential")
        challenge = hashlib.sha256(b"recover-admin-assertion-v1\x00" +
                                   bytes.fromhex(fingerprint) + secrets.token_bytes(32)).digest()
        expires = min(intent["expires"], int(time.time()) + 120)
        db.execute("INSERT OR REPLACE INTO admin_assertion_challenges VALUES (?,?,?,?,?)",
                   (request_id, operator, fingerprint, challenge, expires))
        db.commit()
        return intent, challenge, ids
    except BaseException:
        db.rollback()
        raise

def verify(db, policy, operator, request_id, response_json):
    """Consume assertion challenge and update counter atomically.
    Returns verified intent evidence only, not an execution authorization.
    """
    scope(policy, operator)
    if not isinstance(response_json, str) or not 0 < len(response_json) <= 65536:
        raise ValueError("invalid response")
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent, fingerprint = load(db, request_id, operator)
        if intent["action"] not in policy["allowed_actions"]:
            raise PermissionError("action denied")
        row = db.execute("SELECT challenge,expires FROM admin_assertion_challenges "
                         "WHERE request_id=? AND operator=? AND fingerprint=? AND expires>?",
                         (request_id, operator, fingerprint, int(time.time()))).fetchone()
        if not row:
            raise ValueError("challenge unavailable")
        credential = parse_authentication_credential_json(response_json)
        stored = db.execute("SELECT public_key,sign_count FROM credentials WHERE id=? AND operator=?",
                            (credential.raw_id, operator)).fetchone()
        if not stored:
            raise PermissionError("credential denied")
        result = verify_authentication_response(
            credential=credential, expected_challenge=row[0],
            expected_rp_id=policy["rp_id"], expected_origin=policy["origin"],
            credential_public_key=stored[0], credential_current_sign_count=stored[1],
            require_user_verification=True)
        if result.credential_id != credential.raw_id:
            raise ValueError("credential mismatch")
        load(db, request_id, operator)
        if db.execute("DELETE FROM admin_assertion_challenges WHERE request_id=? AND challenge=? AND expires>?",
                      (request_id, row[0], int(time.time()))).rowcount != 1:
            raise ValueError("challenge expired")
        if db.execute("UPDATE credentials SET sign_count=? WHERE id=? AND operator=? AND sign_count=?",
                      (result.new_sign_count, credential.raw_id, operator, stored[1])).rowcount != 1:
            raise ValueError("credential changed")
        db.commit()
        return intent, fingerprint
    except BaseException:
        db.rollback()
        raise
