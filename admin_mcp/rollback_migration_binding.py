"""Pure validation for the independent rollback-to-migration handoff.

No signer calls, credential creation, authorization grants, or live execution.
Use only with a genuine signer response and the exact reviewed migration plan.
"""
import re
import time
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from approval_rollback_authorization import DOMAIN
from approval_audit_chain import canonical

ROOT="/var/lib/recover-admin-v2/control"

def verify_response(value,reviewed,request_id,key,release_key,*,minimum_seconds=0,now=None):
    if now is None:now=int(time.time())
    if type(minimum_seconds) is not int or not 0<=minimum_seconds<=300:
        raise ValueError("invalid minimum lifetime")
    if not isinstance(request_id,str) or not re.fullmatch("[0-9a-f]{64}",request_id):
        raise ValueError("exact rollback request required")
    if type(key) is not bytes or len(key)!=32 or type(release_key) is not bytes or len(release_key)!=32 or key==release_key:
        raise PermissionError("distinct pinned rollback key required")
    if type(value) is not dict or set(value)!={"authorization","signature"}:
        raise ValueError("exact signer response required")
    auth=value["authorization"]
    if type(auth) is not dict or set(auth)!={"root","from","to","nonce","expires"}:
        raise ValueError("invalid rollback authorization")
    target,source=reviewed["target"],reviewed["source"]
    if any(not isinstance(c,str) or not re.fullmatch("[0-9a-f]{40}",c) for c in (target,source)) or target==source:
        raise ValueError("distinct exact revisions required")
    if (auth["root"],auth["from"],auth["to"],auth["nonce"])!=(ROOT,target,source,request_id):
        raise PermissionError("rollback request or migration scope mismatch")
    if type(auth["expires"]) is not int or not now<auth["expires"]<=now+300 or auth["expires"]-now<minimum_seconds:
        raise PermissionError("fresh rollback approval required")
    if not isinstance(value["signature"],str) or not re.fullmatch("[0-9a-f]{128}",value["signature"]):
        raise ValueError("invalid signature encoding")
    signature=bytes.fromhex(value["signature"])
    Ed25519PublicKey.from_public_bytes(key).verify(signature,DOMAIN+canonical(auth))
    return auth,signature,key

def request_parameters(reviewed):
    target,source=reviewed["target"],reviewed["source"]
    if any(not isinstance(c,str) or not re.fullmatch("[0-9a-f]{40}",c) for c in (target,source)) or target==source:
        raise ValueError("distinct exact revisions required")
    return {"root":ROOT,"source":target,"target":source}
