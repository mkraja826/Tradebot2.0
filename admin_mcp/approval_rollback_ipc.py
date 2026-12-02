"""Fixture-only signing transport. No execution or public HTTP endpoint."""
import socket
import os
import re
import json
import time
import sqlite3
from webauthn.helpers.exceptions import InvalidAuthenticationResponse
from contextlib import closing
from approval_evidence import peer_uid
from approval_rollback_issue import issue
from approval_rollback_authorization import DOMAIN
from approval_audit_chain import canonical
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

def read(sock,limit=2048):
    deadline=time.monotonic()+3
    data=bytearray()
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result: raise ValueError("duplicate field")
            result[k]=v
        return result
    while len(data)<=limit:
        remaining=deadline-time.monotonic()
        if remaining<=0: raise TimeoutError("deadline")
        sock.settimeout(remaining)
        b=sock.recv(1)
        if b==b"\n": return json.loads(data,object_pairs_hook=unique)
        if not b: break
        data.extend(b)
    raise ValueError("invalid frame")

def send(sock,obj,limit=2048):
    data=canonical(obj)
    if len(data)>limit: raise ValueError("oversized frame")
    sock.settimeout(3)
    sock.sendall(data+b"\n")

def authenticate(sock,uid):
    if type(uid) is not int or uid<=0 or peer_uid(sock)!=uid:
        raise PermissionError("peer denied")

def handle(sock,db,policy,key,client_uid,*,protected=False,defer=False):
    def respond(obj,limit=2048):
        if defer: return obj,limit
        send(sock,obj,limit)
    authenticate(sock,client_uid)
    obj=read(sock,131072 if protected else 2048)
    if protected:
        from approval_webauthn import options,complete
        import approval_intent
        if type(obj) is not dict: raise ValueError('invalid request')
        from connector_authorization import configured_policy
        policy=configured_policy(policy,obj.get('operator'))
        op=obj.get('op')
        if op=='bootstrap_request':
            if set(obj)!={'op','operator','parameters'}:raise ValueError('invalid bootstrap request')
            from bootstrap_rollback import ACTION
            from connector_authorization import connector_authorized
            # Requests themselves require the separately configured owner scope.
            if not connector_authorized(policy,obj['operator'],dict(operator=obj['operator'],action=ACTION,created=int(time.time()))):
                raise PermissionError('bootstrap owner authorization required')
            rid,fp=approval_intent.create(db,policy,obj['operator'],ACTION,obj['parameters'])
            return respond(dict(request_id=rid,fingerprint=fp))
        if op=='bootstrap_issue':
            if set(obj)!={'op','operator','request_id','fingerprint'}:raise ValueError('invalid bootstrap claim')
            from bootstrap_rollback import issue as issue_bootstrap
            auth,sig=issue_bootstrap(db,policy,obj['operator'],obj['request_id'],obj['fingerprint'],key)
            return respond(dict(authorization=auth,signature=sig.hex()))
        if op=='request':
            if set(obj)!={'op','operator','root','source','target'}: raise ValueError('invalid request')
            rid,fp=approval_intent.create(db,policy,obj['operator'],'rollback_version',{'root':obj['root'],'from_commit':obj['source'],'commit_sha':obj['target']})
            return respond({'request_id':rid,'fingerprint':fp})
        if op == "review":
            if set(obj) != {"op", "operator", "request_id"}:
                raise ValueError("invalid review")
            intent, fp = approval_intent.load(db, obj["request_id"], obj["operator"])
            if intent["action"] != "rollback_version":
                raise PermissionError("rollback required")
            from approval_webauthn import scope
            scope(db, policy, obj["operator"], obj["request_id"], fp)
            return respond({"intent": intent, "fingerprint": fp})
        fields={'op','operator','request_id','fingerprint'}
        if op=='outcome': fields.add('outcome')
        if op=='complete': fields|={'challenge','response'}
        if op not in ('options','complete','issue','outcome','inspect') or set(obj)!=fields: raise ValueError('invalid operation')
        operator,rid,fp=(obj[k] for k in ('operator','request_id','fingerprint'))
        if not isinstance(operator,str) or any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in (rid,fp)): raise ValueError('invalid binding')
        intent,actual=approval_intent.load(db,rid,operator)
        if intent['action']!='rollback_version' or actual!=fp: raise PermissionError('rollback scope denied')
        if op=='inspect':
            return respond({'parameters':intent['parameters'],'fingerprint':actual})
        if op=='outcome':
            from approval_execution import record_outcome
            if obj['outcome'] not in ('succeeded','unknown'): raise ValueError('invalid outcome')
            record_outcome(db,rid,obj['outcome'])
            return respond({'status':'recorded'})
        if op=='options':
            return respond(options(db,policy,operator,rid,fp),131072)
        if op=='complete':
            return respond(complete(db,policy,operator,rid,fp,obj['challenge'],obj['response']))
        obj={k:obj[k] for k in ('operator','request_id','fingerprint')}
    if type(obj) is not dict or set(obj)!={"operator","request_id","fingerprint"}:
        raise ValueError("invalid request")
    if not isinstance(obj["operator"],str) or any(not isinstance(obj[k],str) or not re.fullmatch("[0-9a-f]{64}",obj[k]) for k in ("request_id","fingerprint")):
        raise ValueError("invalid binding")
    auth,sig=issue(db,policy,obj["operator"],obj["request_id"],obj["fingerprint"],key)
    return respond({"authorization":auth,"signature":sig.hex()})

def submit(path,server_uid,operator,request_id,fingerprint,public_key,root,source,target,*,protected=False):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        authenticate(sock,server_uid)
        obj=dict(operator=operator,request_id=request_id,fingerprint=fingerprint)
        if protected: obj["op"]="issue"
        send(sock,obj)
        result=read(sock)
        if type(result) is not dict or set(result)!={"authorization","signature"}: raise ValueError("invalid response")
        auth=result["authorization"]
        if type(auth) is not dict or set(auth)!={"root","from","to","nonce","expires"} or (auth["root"],auth["from"],auth["to"],auth["nonce"])!=(root,source,target,request_id) or type(auth["expires"]) is not int or not int(time.time())<auth["expires"]<=int(time.time())+300:
            raise ValueError("wrong authorization")
        sig=bytes.fromhex(result["signature"])
        Ed25519PublicKey.from_public_bytes(public_key).verify(sig,DOMAIN+canonical(auth))
        return auth,sig

def serve(listener,db_uri,policy,key,client_uid,*,connection_factory=None):
    if os.geteuid()<=0 or os.geteuid()==client_uid: raise PermissionError("distinct signer required")
    while True:
        conn,_=listener.accept()
        with conn:
            try:
                with (connection_factory() if connection_factory is not None else closing(sqlite3.connect(db_uri,uri=True,timeout=3))) as db:
                    response,limit=handle(conn,db,policy,key,client_uid,protected=True,defer=True)
                send(conn,response,limit)
            except (OSError,ValueError,TypeError,sqlite3.Error,KeyError,InvalidAuthenticationResponse):
                continue

def assertion_request(path,server_uid,operator,request_id,fingerprint,*,challenge=None,response=None):
    obj=dict(op="options",operator=operator,request_id=request_id,fingerprint=fingerprint)
    if challenge is not None or response is not None:
        if not isinstance(challenge,str) or type(response) is not dict: raise ValueError("invalid assertion")
        obj.update(op="complete",challenge=challenge,response=response)
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        authenticate(sock,server_uid)
        send(sock,obj,131072)
        result=read(sock,131072)
    if type(result) is not dict or result.get("fingerprint")!=fingerprint: raise ValueError("wrong binding")
    if obj["op"]=="complete" and result!={"status":"approved","fingerprint":fingerprint}: raise ValueError("unconfirmed approval")
    return result

def protected_call(path,server_uid,obj):
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        authenticate(sock,server_uid)
        send(sock,obj)
        return read(sock)
