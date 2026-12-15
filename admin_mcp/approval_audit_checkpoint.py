"""Offline checkpoint verification; trusted latest checkpoint supplied externally."""
import json
import re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from approval_audit_chain import canonical, verify

def verify_checkpoint(stream, key, archive_id, checkpoint, signature, public_key):
    if type(checkpoint) is not dict or set(checkpoint)!={"archive_id","count","head"}:
        raise ValueError("invalid checkpoint")
    count=checkpoint["count"]
    head=checkpoint["head"]
    if checkpoint["archive_id"]!=archive_id or type(count) is not int or count<0 or not isinstance(head,str) or not re.fullmatch("[0-9a-f]{64}",head):
        raise ValueError("invalid checkpoint binding")
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature,b"recover-audit-checkpoint-v1\x00"+canonical(checkpoint))
    total,latest=verify(stream,key)
    if total<count:
        raise ValueError("archive truncated")
    stream.seek(0)
    actual="0"*64
    for _ in range(count):
        actual=json.loads(stream.readline())["mac"]
    if actual!=head:
        raise ValueError("archive rollback or fork")
    return total,latest
