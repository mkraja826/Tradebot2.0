"""Candidate TLS transport. Trusted configuration and dedicated retention DB required."""
import ssl
import socket
import hashlib
import json
import re
import time
from approval_remote_retention import retain,latest,verify_receipt

LIMIT=16384

def server_context(ca,cert,key):
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert,key)
    ctx.load_verify_locations(ca)
    ctx.verify_mode=ssl.CERT_REQUIRED
    return ctx

def client_context(ca,cert,key):
    ctx=ssl.create_default_context(ssl.Purpose.SERVER_AUTH,cafile=ca)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_3
    ctx.load_cert_chain(cert,key)
    return ctx

def identity(sock):
    return hashlib.sha256(sock.getpeercert(binary_form=True)).hexdigest()

def remaining(sock,deadline):
    seconds=deadline-time.monotonic()
    if seconds<=0: raise TimeoutError("request deadline")
    sock.settimeout(seconds)

def pins(value):
    values=(value,) if isinstance(value,str) else value
    if not isinstance(values,(tuple,list)) or not 1<=len(values)<=2 or not all(isinstance(x,str) and re.fullmatch("[0-9a-f]{64}",x) for x in values) or len(set(values))!=len(values):
        raise ValueError("invalid certificate pins")
    return set(values)

def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError("duplicate field")
        result[key]=value
    return result

def read(sock,deadline):
    data=bytearray()
    while len(data)<=LIMIT:
        remaining(sock,deadline)
        b=sock.recv(1)
        if b==b"\n":
            return json.loads(data,object_pairs_hook=unique)
        if not b:
            break
        data.extend(b)
    raise ValueError("invalid frame")

def send(sock,obj,deadline):
    data=json.dumps(obj,separators=(",",":"),allow_nan=False).encode("ascii")
    if len(data)>LIMIT: raise ValueError("oversized frame")
    remaining(sock,deadline)
    sock.sendall(data+b"\n")

def dispatch(db,peer,writer,bootstrapper,archive_id,signer_key,receipt_key,obj,revoked=()):
    if peer in revoked: raise PermissionError("revoked certificate")
    writer,bootstrapper=pins(writer),pins(bootstrapper)
    if not isinstance(revoked,(list,tuple)) or not all(isinstance(x,str) and re.fullmatch("[0-9a-f]{64}",x) for x in revoked):
        raise ValueError("invalid revocation list")
    if peer in revoked: raise PermissionError("revoked certificate")
    if writer & bootstrapper: raise ValueError("overlapping roles")
    if type(obj) is not dict: raise ValueError("invalid request")
    op=obj.get("op")
    if op=="latest":
        if peer not in writer: raise PermissionError("reader denied")
        if set(obj)!={"op","nonce"}: raise ValueError("invalid fields")
        receipt,sig=latest(db,archive_id,obj["nonce"],receipt_key)
    elif op in ("retain","bootstrap"):
        if peer not in (bootstrapper if op=="bootstrap" else writer): raise PermissionError("writer denied")
        if set(obj)!={"op","nonce","checkpoint","signature","extension"}: raise ValueError("invalid fields")
        receipt,sig=retain(db,archive_id,obj["checkpoint"],bytes.fromhex(obj["signature"]),signer_key,receipt_key,obj["nonce"],extension_signature=bytes.fromhex(obj["extension"]),bootstrap=op=="bootstrap")
    else:
        raise ValueError("unknown operation")
    return {"receipt":receipt,"signature":sig.hex()}

def handle(raw,ctx,db,**config):
    deadline=time.monotonic()+5
    remaining(raw,deadline)
    with ctx.wrap_socket(raw,server_side=True) as sock:
        send(sock,dispatch(db,identity(sock),**config,obj=read(sock,deadline)),deadline)

def request(host,port,ctx,server_pin,obj,receipt_public_key,archive_id,*,revoked=()):
    deadline=time.monotonic()+5
    with socket.create_connection((host,port),timeout=5) as raw:
        remaining(raw,deadline)
        with ctx.wrap_socket(raw,server_hostname=host) as sock:
            if identity(sock) in revoked or identity(sock) not in pins(server_pin): raise PermissionError("server pin mismatch")
            send(sock,obj,deadline)
            response=read(sock,deadline)
    receipt=response["receipt"]
    checkpoint=obj.get("checkpoint",receipt["checkpoint"])
    if checkpoint["archive_id"]!=archive_id: raise ValueError("archive mismatch")
    verify_receipt(receipt,bytes.fromhex(response["signature"]),checkpoint,obj["nonce"],receipt_public_key)
    return receipt
