"""Mount M19 alongside the existing authenticated dashboard, opt-in only.

Reuse the deployed PIN-aware StrategyAPI.authorize and maintenance CSRF guard.
No login implementation, PIN changes, tokens in storage or independent listener.
"""
import json
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from .strategy_control import Registry, Invalid, Conflict

PREFIX="/api/gold/v23/strategies"
PAGE="/strategy-controls-v23"
ASSETS={PAGE:("strategy-controls.html","text/html; charset=utf-8"),
        PAGE+".js":("strategy-controls.js","application/javascript; charset=utf-8"),
        PAGE+".css":("strategy-controls.css","text/css; charset=utf-8")}

class ControlAPI:
    def __init__(self,registry,existing_api):
        if (not isinstance(registry,Registry) or not callable(getattr(existing_api,"authorize",None))
            or not callable(getattr(existing_api,"session_authorized",None))
            or not callable(getattr(getattr(existing_api,"maintenance",None),"authorize",None))):
            raise Invalid("existing_pin_aware_dashboard_required")
        registry.snapshot() # No HTTP startup initialization.
        self.registry,self.existing_api=registry,existing_api
    def authorize(self,headers,peer):
        subject=self.existing_api.authorize(headers,peer)
        if not subject:
            raise PermissionError("authenticated_owner_required")
        return subject
    def dispatch(self,method,target,headers,peer,payload=None):
        self.authorize(headers,peer)
        u=urlsplit(target)
        q=parse_qs(u.query,keep_blank_values=True)
        if method=="GET" and u.path==PREFIX and not q:
            return 200,dict(policy=self.registry.snapshot(),csrf=self.existing_api.maintenance.csrf,
                            execution_effect="none",runtime_connected=False)
        if method=="GET" and u.path==PREFIX+"/history":
            if set(q)-{"before"} or any(len(v)!=1 for v in q.values()):
                raise Invalid("invalid_query")
            before=int(q["before"][0]) if "before" in q else None
            return 200,dict(audit=self.registry.history(before=before),execution_effect="none")
        if method=="POST" and u.path==PREFIX+"/policy" and not q:
            if not self.existing_api.maintenance.authorize(headers):
                raise PermissionError("same_origin_owner_csrf_required")
            if not isinstance(payload,dict) or set(payload)!={"family","mode","risk_percent","expected_revision"}:
                raise Invalid("invalid_payload")
            try:
                saved=self.registry.change(**payload,actor=self.existing_api.maintenance.owner_email)
                confirmed=self.registry.snapshot()
                if confirmed!=saved:
                    raise Conflict("superseded")
                return 200,dict(policy=confirmed,confirmed=True,execution_effect="none",runtime_connected=False)
            except Conflict:
                return 409,dict(error="stale_revision",policy=self.registry.snapshot(),execution_effect="none")
        return 404,dict(error="not_found")
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise Invalid("duplicate_json_field")
        d[k]=v
    return d
def mount(base,api,allowed_hosts=(),*,asset_dir=None):
    if api is None: return base
    root=Path(asset_dir) if asset_dir else Path(__file__).with_name("control_ui")
    assets={}
    for route,(name,mime) in ASSETS.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or p.stat().st_size>65536:
            raise Invalid("invalid_control_asset")
        assets[route]=(p.read_bytes(),mime)
    hosts={"localhost","127.0.0.1",*(h.lower() for h in allowed_hosts)}
    class Handler(base):
        def v23_route(self,method,body=True):
            path=urlsplit(self.path).path
            if path not in assets and path!=PREFIX and not path.startswith(PREFIX+"/"):
                return False
            mime="application/json; charset=utf-8"
            try:
                if len(self.headers.get_all("Host",[]))!=1 or self.headers.get("Host","").split(":")[0].lower() not in hosts:
                    raise PermissionError("invalid_host")
                api.authorize(self.headers,self.client_address[0])
                if path in assets and method=="GET":
                    data,mime=assets[path]
                    code=200
                else:
                    payload=None
                    if method=="POST":
                        if (self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1
                            or self.headers.get("Content-Type")!="application/json"):
                            raise Invalid("invalid_body")
                        size=int(self.headers.get("Content-Length","0"))
                        if not 0<size<=2048: raise Invalid("invalid_body")
                        raw=self.rfile.read(size)
                        if len(raw)!=size: raise Invalid("incomplete_body")
                        payload=json.loads(raw,object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(Invalid("nonfinite")))
                    code,result=api.dispatch(method,self.path,self.headers,self.client_address[0],payload)
                    data=json.dumps(result,allow_nan=False,separators=(",",":")).encode()
            except PermissionError:
                code,data=403,b'{"error":"forbidden"}'
            except (ValueError,TypeError):
                code,data=400,b'{"error":"invalid_request"}'
            except Exception:
                code,data=503,b'{"error":"strategy_service_unavailable","severity":"warning"}'
            self._headers(len(data),mime,code)
            if body: self.wfile.write(data)
            return True
        def do_GET(self):
            if not self.v23_route("GET"): super().do_GET()
        def do_HEAD(self):
            if not self.v23_route("GET",False): super().do_HEAD()
        def do_POST(self):
            if not self.v23_route("POST"): super().do_POST()
    return Handler

