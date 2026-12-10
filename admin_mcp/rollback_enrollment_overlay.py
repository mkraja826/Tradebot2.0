"""Temporary static-only enrollment gateway overlay.

Run from a separately reviewed, root-protected versioned directory containing
only this module and rollback_enrollment_page.py. The installed V2 gateway
still handles every existing approval endpoint. No registration writes,
new approval methods, credential copying, signer tokens or release activation.
"""
import os
from pathlib import Path
import sys

HOST="tradingbot.micirql.com"
ROUTE="/admin/approve/rollback-enroll"
ASSETS=(ROUTE,ROUTE+".js")
LIVE=Path("/opt/recover-admin-v2/bootstrap")

def overlay(existing,policy,access,jwks,*,protect=None):
    if policy.get("rp_id")!=HOST or policy.get("origin")!="https://"+HOST:
        raise ValueError("invalid gateway scope")
    if protect is None:
        from enrollment_ingress import protect
    from rollback_enrollment_page import HTML,JS
    operators=frozenset(policy["operators"])
    if not operators:raise ValueError("existing operator policy required")
    def assets(env,start):
        def send(status,body,mime):
            start(status,[("Content-Type",mime),("Cache-Control","no-store"),
                ("Referrer-Policy","no-referrer"),("X-Content-Type-Options","nosniff"),
                ("X-Frame-Options","DENY"),
                ("Content-Security-Policy","default-src 'none'; script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")])
            return [body]
        if (env.get("recover.access_subject") not in operators or
                env.get("wsgi.url_scheme")!="https" or
                env.get("HTTP_HOST") not in (HOST,HOST+":443")):
            return send("403 Forbidden",b"{}","application/json")
        if env.get("REQUEST_METHOD")!="GET":
            return send("405 Method Not Allowed",b"{}","application/json")
        if env.get("PATH_INFO")==ROUTE:
            return send("200 OK",HTML,"text/html; charset=utf-8")
        if env.get("PATH_INFO")==ROUTE+".js":
            return send("200 OK",JS,"text/javascript; charset=utf-8")
        return send("404 Not Found",b"{}","application/json")
    protected=protect(assets,access["issuer"],access["audience"],jwks,access["allowed_subjects"])
    def app(env,start):
        if env.get("PATH_INFO") in ASSETS:return protected(env,start)
        return existing(env,start)
    return app

def main():
    import pwd
    import stat
    local=Path(__file__).resolve().parent
    # Only these two reviewed modules may be loaded from the overlay directory.
    for entry in (*reversed(local.parents),local):
        st=entry.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022:
            raise PermissionError("protected overlay directory required")
    if {p.name for p in local.iterdir()}!={"rollback_enrollment_overlay.py","rollback_enrollment_page.py"}:
        raise PermissionError("exact two-file overlay required")
    for name in ("rollback_enrollment_overlay.py","rollback_enrollment_page.py"):
        st=(local/name).lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=0 or st.st_mode&0o022 or st.st_nlink!=1:
            raise PermissionError("protected overlay source required")
    if os.geteuid()!=pwd.getpwnam("recover-approval").pw_uid or os.geteuid()==0:
        raise PermissionError("existing gateway service identity required")
    # The local directory contains exactly the two reviewed overlay files.
    # All other imports resolve against the existing V2 gateway.
    sys.path.insert(0,str(LIVE))
    sys.path.insert(0,str(local))
    from approval_gateway import build, CONFIG
    from approval_release_startup import read_config
    from enrollment_key_cache import load_keys
    from waitress import serve
    cfg=read_config(CONFIG)
    app=overlay(build(),cfg["policy"],cfg["access"],load_keys)
    serve(app,host="127.0.0.1",port=18768,threads=4,
          max_request_body_size=131072,max_request_header_size=32768,
          channel_timeout=15,clear_untrusted_proxy_headers=True)

if __name__=="__main__":main()
