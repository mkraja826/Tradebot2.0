import os
import re
import time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from approval_audit_chain import canonical
from approval_activation_guard import sync_directory

DOMAIN=b"recover-isolated-rollback-v1\x00"

def consume(root,current,target,authorization,signature,key):
    if type(authorization) is not dict or set(authorization)!={"root","from","to","nonce","expires"}:
        raise ValueError("invalid authorization")
    if (authorization["root"],authorization["from"],authorization["to"])!=(str(root),current,target):
        raise PermissionError("wrong rollback scope")
    nonce=authorization["nonce"]
    now=int(time.time())
    if not isinstance(nonce,str) or not re.fullmatch("[0-9a-f]{64}",nonce) or type(authorization["expires"]) is not int or not now<authorization["expires"]<=now+300:
        raise ValueError("invalid authorization lifetime")
    Ed25519PublicKey.from_public_bytes(key).verify(signature,DOMAIN+canonical(authorization))
    fd=os.open(Path(root)/(".used-"+nonce),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    try: os.fsync(fd)
    finally: os.close(fd)
    sync_directory(root)
