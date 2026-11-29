"""Fixture-only signing transport. No execution or public HTTP endpoint."""
import socket
import os
import re
import json
import time
import sqlite3
from contextlib import closing
from approval_evidence import peer_uid
from approval_rollback_issue import issue
from approval_rollback_authorization import DOMAIN
from approval_audit_chain import canonical
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

def read(sock):
    deadline=time.monotonic()+3
    data=bytearray()
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result: raise ValueError("duplicate field")
            result[k]=v
        return result
    while len(data)<=2048:
        remaining=deadline-time.monotonic()
        if remaining<=0: raise TimeoutError("deadline")
        sock.settimeout(remaining)
        b=sock.recv(1)
        if b==b"\n": return json.loads(data,object_pairs_hook=unique)
        if not b: break
        data.extend(b)
    raise ValueError("invalid frame")

def send(sock,obj):
    data=canonical(obj)
    if len(data)>2048: raise ValueError("oversized frame")
    sock.settimeout(3)
    sock.sendall(data+b"\n")

def authenticate(sock,uid):
    if type(uid) is not int or uid<=0 or peer_uid(sock)!=uid:
        raise PermissionError("peer denied")

def handle(sock,db,policy,key,client_uid):
    authenticate(sock,client_uid)
    obj=read(sock)
    if type(obj) is not dict or set(obj)!={"operator","request_id","fingerprint"}:
        raise ValueError("invalid request")
    if not isinstance(obj["operator"],str) or any(not isinstance(obj[k],str) or not re.fullmatch("[0-9a-f]{64}",obj[k]) for k in ("request_id","fingerprint")):
        raise ValueError("invalid binding")
    auth,sig=issue(db,policy,obj["operator"],obj["request_id"],obj["fingerprint"],key)
    send(sock,{"authorization":auth,"signature":sig.hex()})

def submit(path,server_uid,operator,request_id,fingerprint,public_key,root,source,target):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        authenticate(sock,server_uid)
        send(sock,dict(operator=operator,request_id=request_id,fingerprint=fingerprint))
        result=read(sock)
        if type(result) is not dict or set(result)!={"authorization","signature"}: raise ValueError("invalid response")
        auth=result["authorization"]
        if type(auth) is not dict or set(auth)!={"root","from","to","nonce","expires"} or (auth["root"],auth["from"],auth["to"],auth["nonce"])!=(root,source,target,request_id) or type(auth["expires"]) is not int or not int(time.time())<auth["expires"]<=int(time.time())+300:
            raise ValueError("wrong authorization")
        sig=bytes.fromhex(result["signature"])
        Ed25519PublicKey.from_public_bytes(public_key).verify(sig,DOMAIN+canonical(auth))
        return auth,sig

def serve(listener,db_uri,policy,key,client_uid):
    if os.geteuid()<=0 or os.geteuid()==client_uid: raise PermissionError("distinct signer required")
    while True:
        conn,_=listener.accept()
        with conn:
            try:
                with closing(sqlite3.connect(db_uri,uri=True,timeout=3)) as db:
                    handle(conn,db,policy,key,client_uid)
            except (OSError,ValueError,TypeError,sqlite3.Error):
                continue
