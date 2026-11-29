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
        row=db.execute("""SELECT a.approved_at FROM recorded_approvals a JOIN credentials c ON c.id=a.credential_id AND c.operator=a.operator WHERE a.request_id=? AND a.operator=? AND a.fingerprint=?""",(request_id,operator,fingerprint)).fetchone()
        now=int(time.time())
        if not row or not intent["created"]<=row[0]<=now<intent["expires"]: raise PermissionError("approval unavailable")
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
