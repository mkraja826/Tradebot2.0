"""Independent retention host primitive; transport and provisioning are separate."""
import sqlite3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey,Ed25519PrivateKey
from approval_audit_chain import canonical
import re

DOMAIN=b"recover-audit-checkpoint-v1\x00"
RECEIPT=b"recover-remote-receipt-v1\x00"

def validate(checkpoint,archive_id,signature,public_key):
    if type(checkpoint) is not dict or set(checkpoint)!={"archive_id","count","head"}:
        raise ValueError("invalid checkpoint")
    if checkpoint["archive_id"]!=archive_id or type(checkpoint["count"]) is not int or checkpoint["count"]<0 or not isinstance(checkpoint["head"],str) or not re.fullmatch("[0-9a-f]{64}",checkpoint["head"]):
        raise ValueError("invalid binding")
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature,DOMAIN+canonical(checkpoint))

def retain(db,archive_id,checkpoint,signature,public_key,receipt_key,nonce,extension_signature=None,*,bootstrap=False):
    validate(checkpoint,archive_id,signature,public_key)
    if not isinstance(nonce,str) or not re.fullmatch("[0-9a-f]{64}",nonce) or db.in_transaction:
        raise ValueError("invalid request")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS remote_checkpoints (archive TEXT PRIMARY KEY, count INTEGER NOT NULL, head TEXT NOT NULL)")
    db.execute("BEGIN IMMEDIATE")
    try:
        old=db.execute("SELECT count,head FROM remote_checkpoints WHERE archive=?",(archive_id,)).fetchone()
        count,head=checkpoint["count"],checkpoint["head"]
        if old is None and not bootstrap:
            raise ValueError("explicit bootstrap required")
        if old is not None and bootstrap:
            raise ValueError("already initialized")
        if old and (count<old[0] or (count==old[0] and head!=old[1])):
            raise ValueError("rollback or fork")
        if old and count>old[0]:
            # The signer must attest the exact old and new heads after checking
            # the old prefix against its authenticated local archive.
            statement={"archive_id":archive_id,"previous_count":old[0],"previous_head":old[1],"checkpoint":checkpoint}
            Ed25519PublicKey.from_public_bytes(public_key).verify(extension_signature or b"",b"recover-extension-v1\x00"+canonical(statement))
        db.execute("INSERT INTO remote_checkpoints VALUES (?,?,?) ON CONFLICT(archive) DO UPDATE SET count=excluded.count,head=excluded.head",(archive_id,count,head))
        db.commit()
    except BaseException:
        db.rollback()
        raise
    receipt={"checkpoint":checkpoint,"nonce":nonce}
    return receipt,Ed25519PrivateKey.from_private_bytes(receipt_key).sign(RECEIPT+canonical(receipt))

def verify_receipt(receipt,signature,checkpoint,nonce,public_key):
    if receipt!={"checkpoint":checkpoint,"nonce":nonce}:
        raise ValueError("receipt mismatch")
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature,RECEIPT+canonical(receipt))

def latest(db,archive_id,nonce,receipt_key):
    """Fresh challenge-bound read; never silently initializes missing state."""
    if not isinstance(nonce,str) or not re.fullmatch("[0-9a-f]{64}",nonce):
        raise ValueError("invalid nonce")
    row=db.execute("SELECT count,head FROM remote_checkpoints WHERE archive=?",(archive_id,)).fetchone()
    if row is None:
        raise ValueError("missing retained checkpoint")
    receipt={"checkpoint":{"archive_id":archive_id,"count":row[0],"head":row[1]},"nonce":nonce}
    return receipt,Ed25519PrivateKey.from_private_bytes(receipt_key).sign(RECEIPT+canonical(receipt))
