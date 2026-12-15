"""Transaction-bound WebAuthn approval recording; never executes actions."""
import base64
import hashlib
import json
import secrets
import time
from webauthn import verify_authentication_response
from webauthn.helpers import parse_authentication_credential_json
import approval_intent
from enrollment_controller import check_scope

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS approval_assertions (
        request_id TEXT PRIMARY KEY, operator TEXT NOT NULL,
        fingerprint TEXT NOT NULL, challenge BLOB NOT NULL UNIQUE,
        expires INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS recorded_approvals (
        request_id TEXT PRIMARY KEY, operator TEXT NOT NULL,
        fingerprint TEXT NOT NULL, credential_id BLOB NOT NULL,
        approved_at INTEGER NOT NULL)""")
    db.commit()

def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")

def scope(db, policy, operator, request_id, fingerprint):
    check_scope(operator, policy)
    intent, actual = approval_intent.load(db, request_id, operator)
    if not isinstance(fingerprint, str) or not secrets.compare_digest(actual, fingerprint):
        raise ValueError("transaction mismatch")
    if intent["action"] not in policy["allowed_actions"]:
        raise PermissionError("action denied")
    if db.execute("SELECT 1 FROM recorded_approvals WHERE request_id=?", (request_id,)).fetchone():
        raise PermissionError("already approved")
    return intent

def options(db, policy, operator, request_id, fingerprint):
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent = scope(db, policy, operator, request_id, fingerprint)
        ids = db.execute("SELECT id FROM credentials WHERE operator=?", (operator,)).fetchall()
        if not ids:
            raise PermissionError("no credential")
        from host_operation_spec import FIELDS as HOST_FIELDS
        host=intent.get('environment')=='recover-admin-operations' and intent.get('parameters',{}).get('operation') in HOST_FIELDS
        if host:
            from operation_ipc import call
            root_options=call('/run/recover-admin-host.sock',0,'options',request_id=request_id,fingerprint=fingerprint)
            if root_options['fingerprint']!=fingerprint or root_options['rpId']!=policy['rp_id']:
                raise PermissionError('root passkey scope mismatch')
            challenge=base64.urlsafe_b64decode(root_options['challenge']+'='*(-len(root_options['challenge'])%4))
            if len(challenge)!=32:raise ValueError('invalid root challenge')
            root_ids={c['id'] for c in root_options['allowCredentials']}
            ids=[row for row in ids if encode(row[0]) in root_ids]
            if not ids:raise PermissionError('root and gateway credential registries differ')
        else:challenge = hashlib.sha256(b"recover-approval-v1\\x00" + secrets.token_bytes(32) + bytes.fromhex(fingerprint)).digest()
        expires = min(intent["expires"], int(time.time()) + 60)
        db.execute("INSERT INTO approval_assertions VALUES (?,?,?,?,?) ON CONFLICT(request_id) DO UPDATE SET operator=excluded.operator,fingerprint=excluded.fingerprint,challenge=excluded.challenge,expires=excluded.expires", (request_id,operator,fingerprint,challenge,expires))
        db.commit()
        return {"fingerprint":fingerprint,"rpId":policy["rp_id"],"challenge":encode(challenge),"allowCredentials":[{"type":"public-key","id":encode(r[0])} for r in ids]}
    except BaseException:
        db.rollback()
        raise

def complete(db, policy, operator, request_id, fingerprint, challenge, response):
    if type(response) is not dict:
        raise ValueError("invalid assertion")
    raw = json.dumps(response, allow_nan=False)
    if len(raw) > 65536 or not isinstance(challenge,str) or len(challenge)!=43:
        raise ValueError("invalid assertion")
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent=scope(db, policy, operator, request_id, fingerprint)
        row = db.execute("SELECT challenge,expires FROM approval_assertions WHERE request_id=? AND operator=? AND fingerprint=?", (request_id,operator,fingerprint)).fetchone()
        if not row or row[1] <= int(time.time()) or not secrets.compare_digest(encode(row[0]),challenge):
            raise ValueError("challenge unavailable")
        credential = parse_authentication_credential_json(raw)
        stored = db.execute("SELECT public_key,sign_count FROM credentials WHERE id=? AND operator=?", (credential.raw_id,operator)).fetchone()
        if not stored:
            raise PermissionError("credential denied")
        result = verify_authentication_response(credential=credential,expected_challenge=row[0],expected_rp_id=policy["rp_id"],expected_origin=policy["origin"],credential_public_key=stored[0],credential_current_sign_count=stored[1],require_user_verification=True)
        if result.credential_id != credential.raw_id:
            raise ValueError("credential mismatch")
        from host_operation_spec import FIELDS as HOST_FIELDS
        if intent.get('environment')=='recover-admin-operations' and intent.get('parameters',{}).get('operation') in HOST_FIELDS:
            from operation_ipc import call
            root_result=call('/run/recover-admin-host.sock',0,'approve',request_id=request_id,fingerprint=fingerprint,response=response)
            if root_result!={'status':'approved','fingerprint':fingerprint,'independent_root_verification':True}:
                raise PermissionError('independent root passkey approval unconfirmed')
        scope(db, policy, operator, request_id, fingerprint)
        now = int(time.time())
        if db.execute("DELETE FROM approval_assertions WHERE request_id=? AND challenge=? AND expires>?", (request_id,row[0],now)).rowcount != 1:
            raise ValueError("challenge expired")
        if db.execute("UPDATE credentials SET sign_count=? WHERE id=? AND operator=? AND sign_count=?", (result.new_sign_count,credential.raw_id,operator,stored[1])).rowcount != 1:
            raise ValueError("credential changed")
        db.execute("INSERT INTO recorded_approvals VALUES (?,?,?,?,?)", (request_id,operator,fingerprint,credential.raw_id,now))
        db.commit()
        return {"status":"approved","fingerprint":fingerprint}
    except BaseException:
        db.rollback()
        raise
