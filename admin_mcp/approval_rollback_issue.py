"""Trusted offline issuer; no HTTP route or execution capability."""
import time
import secrets
import approval_intent
from approval_audit_chain import canonical
from approval_rollback_authorization import DOMAIN
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

def issue(db,policy,operator,request_id,fingerprint,private_key):
    if db.in_transaction: raise ValueError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent,actual=approval_intent.load(db,request_id,operator)
        if operator not in policy["operators"] or "rollback_version" not in policy["allowed_actions"] or intent["action"]!="rollback_version" or not secrets.compare_digest(actual,fingerprint):
            raise PermissionError("rollback denied")
        from connector_authorization import FIELD, require_authorization
        # The independent signer requires its own recorded WebAuthn approval,
        # including when called directly rather than via its protected socket.
        passkey_policy={name:value for name,value in policy.items() if name!=FIELD}
        require_authorization(db,passkey_policy,operator,intent,fingerprint)
        now=int(time.time())
        if db.execute("SELECT 1 FROM execution_claims WHERE request_id=?",(request_id,)).fetchone(): raise PermissionError("already claimed")
        p=intent["parameters"]
        auth={"root":p["root"],"from":p["from_commit"],"to":p["commit_sha"],"nonce":request_id,"expires":intent["expires"]}
        validate=getattr(db,"validate_filesystem",lambda: None)
        validate()
        db.execute("INSERT INTO execution_claims VALUES (?,?,?,?,?)",(request_id,fingerprint,operator,p["commit_sha"],now))
        db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",(request_id,"claimed",now))
        db.commit()
        validate()
        sig=Ed25519PrivateKey.from_private_bytes(private_key).sign(DOMAIN+canonical(auth))
        validate()
        return auth,sig
    except BaseException:
        db.rollback()
        raise
