"""Approval-only WSGI gateway. No request issuance or execution routes."""
import json
import logging
import re
from contextlib import closing
from pathlib import Path
import approval_intent
import approval_webauthn
from enrollment_ingress import protect
from enrollment_controller import HOST
from enrollment_rate_limit import EnrollmentLimiter

BASE="/admin/approve"
ORIGIN="https://"+HOST
AUDIT=logging.getLogger("recover.approval.http")
ASSETS={BASE:("approval.html","text/html; charset=utf-8"),BASE+"/page.js":("approval_page.js","text/javascript; charset=utf-8")}
ROUTES={BASE+"/review":{"request_id"},BASE+"/options":{"request_id","fingerprint"},BASE+"/complete":{"request_id","fingerprint","challenge","response"}}

def application(connect,policy,access,jwks,*,rollback_peer=None):
    if policy.get("rp_id")!=HOST or policy.get("origin")!=ORIGIN:
        raise ValueError("invalid policy")
    limiter=EnrollmentLimiter()
    def app(env,start):
        path=env.get("PATH_INFO","")
        def send(status,body,mime="application/json"):
            if mime=="application/json": body=json.dumps(body).encode()
            if path in ROUTES: AUDIT.info("approval route=%s status=%s",path,status.split()[0])
            start(status,[("Content-Type",mime),("Cache-Control","no-store"),("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff"),("X-Frame-Options","DENY"),("Content-Security-Policy","default-src 'none'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")])
            return [body]
        operator=env.get("recover.access_subject")
        if not isinstance(operator,str) or operator not in policy["operators"] or env.get("wsgi.url_scheme")!="https" or env.get("HTTP_HOST") not in (HOST,HOST+":443"):
            return send("403 Forbidden",{})
        method=env.get("REQUEST_METHOD")
        # Static browser assistance only: no signer or enrollment write API.
        if method=="GET" and path in (BASE+"/rollback-enroll",BASE+"/rollback-enroll.js"):
            from rollback_enrollment_page import HTML,JS
            if path.endswith(".js"):
                return send("200 OK",JS,"text/javascript; charset=utf-8")
            return send("200 OK",HTML,"text/html; charset=utf-8")
        if method=="GET" and path in ASSETS:
            name,mime=ASSETS[path]
            return send("200 OK",Path(__file__).with_name(name).read_bytes(),mime)
        if path not in ROUTES: return send("404 Not Found",{})
        if method!="POST" or env.get("HTTP_ORIGIN")!=ORIGIN:
            return send("403 Forbidden",{})
        if not limiter.allow(): return send("429 Too Many Requests",{})
        try:
            size=int(env.get("CONTENT_LENGTH") or 0)
            if env.get("CONTENT_TYPE")!="application/json" or not 0<size<=131072: raise ValueError()
            raw=env["wsgi.input"].read(size)
            if len(raw)!=size: raise ValueError()
            def unique(pairs):
                result={}
                for k,v in pairs:
                    if k in result: raise ValueError("duplicate key")
                    result[k]=v
                return result
            body=json.loads(raw,object_pairs_hook=unique)
            if type(body) is not dict or set(body)!=ROUTES[path]: raise ValueError()
            rid=body["request_id"]
            if not isinstance(rid,str) or not re.fullmatch(r"[0-9a-f]{64}",rid): raise ValueError()
            with closing(connect()) as db:
                local = db.execute("SELECT 1 FROM admin_intents WHERE request_id=?", (rid,)).fetchone()
                if not local and rollback_peer is not None:
                    from approval_rollback_ipc import protected_call, assertion_request
                    if path == BASE+"/review":
                        result = protected_call(*rollback_peer, {"op":"review", "operator":operator, "request_id":rid})
                        return send("200 OK", result)
                    args = (*rollback_peer, operator, rid, body["fingerprint"])
                    if path == BASE+"/options":
                        return send("200 OK", assertion_request(*args))
                    return send("200 OK", assertion_request(*args, challenge=body["challenge"], response=body["response"]))
                if path==BASE+"/review":
                    intent,fp=approval_intent.load(db,rid,operator)
                    approval_webauthn.scope(db,policy,operator,rid,fp)
                    return send("200 OK",{"intent":intent,"fingerprint":fp})
                fp=body["fingerprint"]
                if not isinstance(fp,str) or not re.fullmatch(r"[0-9a-f]{64}",fp): raise ValueError()
                intent,_=approval_intent.load(db,rid,operator)
                if intent["action"]=="rollback_version":
                    if rollback_peer is None: raise PermissionError("protected signer unavailable")
                    from approval_rollback_ipc import assertion_request
                    args=(*rollback_peer,operator,rid,fp)
                    if path==BASE+"/options": return send("200 OK",assertion_request(*args))
                    return send("200 OK",assertion_request(*args,challenge=body["challenge"],response=body["response"]))
                if path==BASE+"/options":
                    return send("200 OK",approval_webauthn.options(db,policy,operator,rid,fp))
                return send("200 OK",approval_webauthn.complete(db,policy,operator,rid,fp,body["challenge"],body["response"]))
        except (ValueError,TypeError,KeyError,PermissionError):
            return send("403 Forbidden",{})
        except Exception:
            return send("503 Service Unavailable",{})
    return protect(app,access["issuer"],access["audience"],jwks,access["allowed_subjects"])
