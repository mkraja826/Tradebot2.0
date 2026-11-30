"""Isolated BTC approval intake. No broker keys, root ledger or order writer.

Only an already-issued root review can be shown. A verified browser assertion is
spooled once for root's independent activation verifier; HTTP never arms trading.
Cloudflare Access JWT validation is mandatory, including on static assets.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import time
from urllib.request import build_opener, HTTPRedirectHandler

from btc_v2_research.demo_activation import (
    RP_ID, ORIGIN, POLICY, b64, challenge, digest, encoded, secure_document,
    validate_request, verify_assertion)

BASE = "/btc/approve"
CONFIG = Path("/etc/recover-btc-v3/approval-web.json")
REVIEW = Path("/etc/recover-btc-v3/activation-review.json")
OPERATORS = Path("/etc/recover-btc-v3/operator-passkeys.json")
SPOOL = Path("/var/lib/recover-btc-v3-approval")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AccessKeys:
    def __init__(self, issuer, *, clock=time.time):
        if not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com", issuer):
            raise ValueError("invalid_access_issuer")
        self.url, self.clock = issuer+"/cdn-cgi/access/certs", clock
        self.keys, self.loaded, self.lock = None, 0, threading.Lock()

    def __call__(self):
        import jwt
        with self.lock:
            if self.keys is not None and 0 <= self.clock()-self.loaded < 3600:
                return self.keys
            with build_opener(NoRedirect()).open(self.url, timeout=5) as response:
                raw=response.read(65537)
            if len(raw)>65536:raise ValueError("oversized_access_keys")
            keys=jwt.PyJWKSet.from_dict(json.loads(raw))
            if not 1<=len(keys.keys)<=16:raise ValueError("invalid_access_keys")
            ids=set()
            for key in keys.keys:
                if key.key_id in ids or not key.key_id or key.algorithm_name!="RS256" or key.key.key_size<2048:
                    raise ValueError("invalid_access_key")
                ids.add(key.key_id)
            self.keys,self.loaded=keys,self.clock()
            return keys


def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:raise ValueError("duplicate_json_key")
        result[k]=v
    return result


def application(config, *, documents=secure_document, spool=SPOOL, keys=None, clock=time.time):
    import jwt
    access=config["access"]
    key_provider=keys or AccessKeys(access["issuer"],clock=clock)
    if (config["rp_id"]!=RP_ID or config["origin"]!=ORIGIN
            or not access["audience"] or not access["allowed_subjects"]):
        raise ValueError("incomplete_approval_policy")
    # Issuer validated even when a separately supplied trusted key provider is used.
    if not re.fullmatch(r"https://[a-z0-9-]+\.cloudflareaccess\.com",access["issuer"]):
        raise ValueError("invalid_access_issuer")
    lock=threading.Lock();attempts={}

    def app(env,start):
        def send(status,body,mime="application/json"):
            raw=encoded(body) if mime=="application/json" else body
            start(status,[("Content-Type",mime),("Cache-Control","no-store"),
                ("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff"),
                ("X-Frame-Options","DENY"),("Content-Security-Policy",
                 "default-src 'none'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
                ("Permissions-Policy","publickey-credentials-get=(self)")])
            return [raw]
        try:
            if env.get("REMOTE_ADDR")!="127.0.0.1" or env.get("HTTP_HOST") not in (RP_ID,RP_ID+":443"):
                raise PermissionError()
            token=env.get("HTTP_CF_ACCESS_JWT_ASSERTION","")
            if not token or len(token)>16384:raise PermissionError()
            header=jwt.get_unverified_header(token)
            matches=[k for k in key_provider().keys if k.key_id==header.get("kid") and k.algorithm_name=="RS256"]
            if header.get("alg")!="RS256" or len(matches)!=1:raise PermissionError()
            claims=jwt.decode(token,matches[0].key,algorithms=["RS256"],issuer=access["issuer"],
                audience=access["audience"],options={"require":["exp","iat","iss","aud","sub"]})
            operator=claims["sub"]
            if operator not in access["allowed_subjects"]:raise PermissionError()
        except Exception:
            return send("403 Forbidden",{})
        path,method=env.get("PATH_INFO"),env.get("REQUEST_METHOD")
        assets={BASE:("demo_approval.html","text/html; charset=utf-8"),
                BASE+"/page.js":("demo_approval.js","text/javascript; charset=utf-8")}
        if method=="GET" and path in assets:
            name,mime=assets[path]
            return send("200 OK",Path(__file__).with_name(name).read_bytes(),mime)
        if path not in (BASE+"/review",BASE+"/complete"):return send("404 Not Found",{})
        if method!="POST" or env.get("HTTP_ORIGIN")!=ORIGIN:return send("403 Forbidden",{})
        try:
            with lock:
                bucket=int(clock())//60
                count=attempts.get(operator,(bucket,0));count=(bucket,count[1]+1) if count[0]==bucket else (bucket,1)
                attempts[operator]=count
                if count[1]>20:return send("429 Too Many Requests",{})
            size=int(env.get("CONTENT_LENGTH") or 0)
            if env.get("CONTENT_TYPE")!="application/json" or not 0<size<=65536:raise ValueError()
            raw=env["wsgi.input"].read(size)
            if len(raw)!=size:raise ValueError()
            body=json.loads(raw,object_pairs_hook=unique)
            expected={"fingerprint"} if path.endswith("/review") else {"fingerprint","assertion"}
            if type(body) is not dict or set(body)!=expected:raise ValueError()
            review=documents(REVIEW);request=review["request"]
            validate_request(request,revision=config["revision"],account=config["account"],now=clock(),approval=True)
            fingerprint=digest(request)
            if body["fingerprint"]!=fingerprint or review["challenge"]!=b64(challenge(request)):
                raise ValueError()
            records=[r for r in documents(OPERATORS)["credentials"] if r.get("operator")==operator and r.get("enabled") is True]
            if not records:raise PermissionError()
            if path.endswith("/review"):
                return send("200 OK",dict(request=request,fingerprint=fingerprint,challenge=review["challenge"],
                    rp_id=RP_ID,user_verification="required",credential_ids=[r["id"] for r in records],
                    transmission_enabled=False))
            assertion=body["assertion"]
            record=next(r for r in records if r["id"]==assertion["id"])
            try:verify_assertion(request,assertion,record,record["sign_count"])
            except Exception:raise PermissionError("passkey_verification_failed") from None
            # No activation writes here: root independently verifies the assertion
            # and consumes its exact issued nonce before publishing any grant.
            envelope=dict(fingerprint=fingerprint,assertion=assertion,received_at=int(clock()),
                          operator_sha256=hashlib.sha256(operator.encode()).hexdigest())
            destination=Path(spool)/(request["nonce"]+".json")
            with lock:
                fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,"wb") as stream:
                    stream.write(encoded(envelope));stream.flush();os.fsync(stream.fileno())
                fd=os.open(spool,os.O_DIRECTORY)
                try:os.fsync(fd)
                finally:os.close(fd)
            return send("200 OK",dict(status="assertion_received",fingerprint=fingerprint,
                                      transmission_enabled=False,activation="root_verification_pending"))
        except FileExistsError:return send("409 Conflict",dict(status="assertion_already_received"))
        except (ValueError,KeyError,TypeError,PermissionError,StopIteration):return send("403 Forbidden",{})
        except Exception:return send("503 Service Unavailable",{})
    return app


def main():
    from wsgiref.simple_server import make_server, WSGIRequestHandler, WSGIServer
    if os.geteuid()==0:raise PermissionError("approval_gateway_must_not_run_as_root")
    config=secure_document(CONFIG)
    # Never log request targets, JWTs, assertions, operator IDs or HTTP headers.
    class QuietHandler(WSGIRequestHandler):
        def log_message(self,*args):pass
    class BoundedServer(WSGIServer):
        def get_request(self):
            connection,address=super().get_request()
            connection.settimeout(10)
            return connection,address
    with make_server("127.0.0.1",18769,application(config),handler_class=QuietHandler,server_class=BoundedServer) as server:
        server.serve_forever()


if __name__=="__main__":main()
