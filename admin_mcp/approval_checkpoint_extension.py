"""Trusted signer primitive; caller holds shared archive lock."""
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_audit_checkpoint import verify_checkpoint
from approval_audit_chain import canonical

def attest(stream,key,archive_id,previous,previous_signature,private_key):
    signer=Ed25519PrivateKey.from_private_bytes(private_key)
    count,head=verify_checkpoint(stream,key,archive_id,previous,previous_signature,signer.public_key().public_bytes_raw())
    checkpoint={"archive_id":archive_id,"count":count,"head":head}
    statement={"archive_id":archive_id,"previous_count":previous["count"],"previous_head":previous["head"],"checkpoint":checkpoint}
    return checkpoint,signer.sign(b"recover-audit-checkpoint-v1\x00"+canonical(checkpoint)),signer.sign(b"recover-extension-v1\x00"+canonical(statement))
