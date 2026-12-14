"""M22 read-only trade review route; reuse existing PIN-aware authorization."""
import json
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from .trade_review import Reviews, validate_filters
from .strategy_analytics import validate_window

PREFIX="/api/gold/v23/reviews"
PAGE="/trade-review-v23"
ASSETS={PAGE:("reviews.html","text/html; charset=utf-8"),
        PAGE+".js":("reviews.js","application/javascript; charset=utf-8"),
        PAGE+".css":("reviews.css","text/css; charset=utf-8")}

class ReviewAPI:
    def __init__(self,reviews,existing_api,*,clock=time.time):
        if (not isinstance(reviews,Reviews) or not callable(getattr(existing_api,"authorize",None))
            or not callable(getattr(existing_api,"session_authorized",None))):
            raise ValueError("existing_pin_aware_dashboard_required")
        self.reviews,self.existing_api,self.clock=reviews,existing_api,clock
    def authorize(self,headers,peer):
        if not self.existing_api.authorize(headers,peer):
            raise PermissionError("authenticated_owner_required")
    def dispatch(self,method,target,headers,peer):
        self.authorize(headers,peer)
        u=urlsplit(target)
        if u.path!=PREFIX: return 404,dict(error="not_found")
        if method!="GET": return 405,dict(error="read_only",execution_effect="none")
        q=parse_qs(u.query,keep_blank_values=True)
        allowed={"start","end","family","regime","outcome","loss_label","trade_id","before_at","before_id","limit","as_of"}
        if not {"start","end"}<=set(q) or set(q)-allowed or any(len(v)!=1 for v in q.values()):
            raise ValueError("invalid_query")
        now=int(self.clock())
        args={k:int(v[0]) if k in ("start","end","before_at","limit","as_of") else v[0] for k,v in q.items()}
        args.setdefault("as_of",now)
        if args["as_of"]>now: raise ValueError("future_as_of")
        validate_filters(**args)
        try:
            data=self.reviews.report(**args)
            json.dumps(data,allow_nan=False)
            return 200,data
        except (OSError,sqlite3.Error,ValueError,TypeError,ArithmeticError,AttributeError):
            return 503,dict(error="trade_review_unavailable",severity="warning",execution_effect="none",
                            runtime_connected=False)
def mount(base,api,allowed_hosts=(),*,asset_dir=None):
    if api is None: return base
    root=Path(asset_dir) if asset_dir else Path(__file__).with_name("review_ui")
    assets={}
    for route,(name,mime) in ASSETS.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or p.stat().st_size>65536:
            raise ValueError("invalid_review_asset")
        assets[route]=(p.read_bytes(),mime)
    hosts={"localhost","127.0.0.1",*(h.lower() for h in allowed_hosts)}
    class Handler(base):
        def v23_review_route(self,method,body=True):
            path=urlsplit(self.path).path
            if path not in assets and path!=PREFIX: return False
            mime="application/json; charset=utf-8"
            try:
                if len(self.headers.get_all("Host",[]))!=1 or self.headers.get("Host","").split(":")[0].lower() not in hosts:
                    raise PermissionError("invalid_host")
                api.authorize(self.headers,self.client_address[0])
                if path in assets and method=="GET":
                    data,mime=assets[path];code=200
                elif path in assets:
                    code,data=405,b'{"error":"read_only"}'
                else:
                    code,result=api.dispatch(method,self.path,self.headers,self.client_address[0])
                    data=json.dumps(result,allow_nan=False,separators=(",",":")).encode()
            except PermissionError:
                code,data=403,b'{"error":"forbidden"}'
            except (ValueError,TypeError,OverflowError):
                code,data=400,b'{"error":"invalid_request"}'
            except Exception:
                code,data=503,b'{"error":"trade_review_unavailable","severity":"warning","execution_effect":"none"}'
            self._headers(len(data),mime,code)
            if body: self.wfile.write(data)
            return True
        def do_GET(self):
            if not self.v23_review_route("GET"): super().do_GET()
        def do_HEAD(self):
            if not self.v23_review_route("GET",False): super().do_HEAD()
        def do_POST(self):
            if not self.v23_review_route("POST"): super().do_POST()
    return Handler

