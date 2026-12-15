"""Trusted signer primitive. Caller must serialize access and protect retention."""
import json
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_chain import canonical,verify
from approval_audit_checkpoint import verify_checkpoint

def advance(stream,key,archive_id,private_key,previous=None):
    signer=Ed25519PrivateKey.from_private_bytes(private_key)
    if previous is not None:
        checkpoint,signature=previous
        count,head=verify_checkpoint(stream,key,archive_id,checkpoint,signature,signer.public_key().public_bytes_raw())
    else:
        count,head=verify(stream,key)
    checkpoint={"archive_id":archive_id,"count":count,"head":head}
    return checkpoint,signer.sign(b"recover-audit-checkpoint-v1\x00"+canonical(checkpoint))
