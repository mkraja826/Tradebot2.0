"""Mount strategy policy and read-only analytics in the existing Nexus handler.

No listener, broker, credentials, engine lifecycle, entry gate or order interface.
Owner/origin/CSRF checks reuse StorageMaintenance. Access assertions reuse the
existing Admin ingress verifier; forwarded email alone never grants access.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import time
from urllib.parse import parse_qs, urlsplit

from research.gold_v22.strategy_registry import Registry, PolicyConflict, PolicyInvalid
from research.gold_v22.strategy_analytics import report

PREFIX = "/api/gold/strategies"
EPOCH = int(datetime.fromisoformat("2026-12-01T00:00:00+05:30").timestamp())


def unique(pairs):
    result = {}
    for key,value in pairs:
        if key in result:
            raise ValueError("duplicate_field")
        result[key] = value
    return result


def read_json(path, limit=2*1024*1024):
    fd = os.open(path, os.O_RDONLY | getattr(os,"O_NOFOLLOW",0))
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size>limit:
            raise ValueError("invalid_snapshot")
        raw = stream.read(limit+1)
    if len(raw)>limit:
        raise ValueError("invalid_snapshot")
    return json.loads(raw,object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite_json")))


class AccessBoundary:
    """Adapter to the existing signed Access ingress, with no new auth scheme."""
    def __init__(self, issuer, audience, subjects, key_provider):
        if len(subjects)!=1:
            raise ValueError("one_existing_owner_subject_required")
        from admin_mcp.enrollment_ingress import protect
        def accepted(env,start):
            start("200 OK",[])
            return [env["recover.access_subject"].encode()]
        self.verify = protect(accepted,issuer,audience,key_provider,subjects)

    def subject(self, headers, peer):
        statuses = []
        body = b"".join(self.verify({"REMOTE_ADDR":peer,
            "HTTP_CF_ACCESS_JWT_ASSERTION":headers.get("Cf-Access-Jwt-Assertion","")},
            lambda code,_headers:statuses.append(code)))
        if statuses != ["200 OK"]:
            raise PermissionError("authenticated_owner_required")
        return body.decode()


class Analytics:
    """Consumes existing sanitized exports. Missing evidence remains unavailable."""
    def __init__(self, path, account, clock=time.time):
        self.path,self.account,self.clock = Path(path),account,clock

    def read(self, start, end, mode):
        if (type(start) is not int or type(end) is not int or start < EPOCH
                or start>=end or end-start>366*86400 or mode not in ("executed","shadow")):
            raise ValueError("invalid_reporting_interval")
        doc = read_json(self.path)
        if (not isinstance(doc,dict) or doc.get("account")!=self.account
                or doc.get("symbol")!="XAUTUSD" or doc.get("environment")!="demo"
                or doc.get("currency")!="USD" or doc.get("reporting_epoch")!=EPOCH
                or type(doc.get("observed_at")) is not int
                or not 0<=int(self.clock())-doc["observed_at"]<=120
                or not isinstance(doc.get("episodes"),list) or not isinstance(doc.get("events"),list)):
            raise ValueError("analytics_evidence_unavailable")
        value = report(doc["episodes"],doc["events"],account=self.account,
                       start=start,end=end,mode=mode)
        value.update(observed_at=doc["observed_at"],reporting_epoch=EPOCH)
        for family,signal in doc.get("last_signals",{}).get(mode,{}).items():
            if (family in value["strategies"] and isinstance(signal,dict)
                    and type(signal.get("closed_at")) is int and EPOCH<=signal["closed_at"]<end
                    and signal.get("direction") in ("LONG","SHORT")):
                value["strategies"][family]["last_signal"] = signal
        return value


class StrategyAPI:
    def __init__(self, registry, maintenance, access, analytics=None, *, clock=time.time, session_authorized=None):
        self.registry,self.maintenance,self.access,self.analytics = registry,maintenance,access,analytics
        self.clock = clock
        self.session_authorized = session_authorized

    def authorize(self, headers, peer):
        subject = self.access.subject(headers,peer)
        if not subject or not self.maintenance.owner_email:
            raise PermissionError("authenticated_owner_required")
        if self.session_authorized is not None and not self.session_authorized(headers):
            raise PermissionError("existing_pin_session_required")
        return subject

    def dispatch(self, method, target, headers, peer, payload=None):
        self.authorize(headers,peer)
        url = urlsplit(target)
        query = parse_qs(url.query,keep_blank_values=True)
        if method=="GET" and url.path==PREFIX and not query:
            policy = self.registry.snapshot()
            return 200,dict(policy=policy,observed_at=int(self.clock()),
                csrf=self.maintenance.csrf,read_only=False,
                reporting_epoch=EPOCH,symbol="XAUTUSD",environment="demo")
        if method=="GET" and url.path==PREFIX+"/history":
            if set(query)-{"before_revision"} or any(len(v)!=1 for v in query.values()):
                raise ValueError("invalid_query")
            before = int(query["before_revision"][0]) if "before_revision" in query else None
            rows = self.registry.history(before_revision=before)
            names = ("revision","actor","family","previous","current","changed_at")
            return 200,dict(audit=[dict(zip(names,row)) for row in reversed(rows)],execution_effect="none")
        if method=="GET" and url.path==PREFIX+"/analytics":
            if set(query)!={"start","end","mode"} or any(len(v)!=1 for v in query.values()):
                raise ValueError("invalid_query")
            if self.analytics is None:
                return 503,dict(error="analytics_unavailable",severity="warning",execution_effect="none")
            try:
                result = self.analytics.read(int(query["start"][0]),int(query["end"][0]),query["mode"][0])
                return 200,result
            except (OSError,ValueError,TypeError,KeyError):
                return 503,dict(error="analytics_unavailable",severity="warning",execution_effect="none")
        if method=="POST" and url.path==PREFIX+"/policy" and not query:
            if not self.maintenance.authorize(headers):
                raise PermissionError("authorized_same_origin_owner_required")
            if not isinstance(payload,dict) or set(payload)!={"family","mode","expected_revision"}:
                raise ValueError("invalid_policy_request")
            try:
                saved = self.registry.change(payload["family"],payload["mode"],
                    expected_revision=payload["expected_revision"],actor=self.maintenance.owner_email)
                confirmed = self.registry.snapshot()
                if confirmed != saved:
                    return 409,dict(error="policy_superseded",policy=confirmed)
                return 200,dict(policy=confirmed,confirmed=True,observed_at=int(self.clock()),
                                execution_effect="strategy_policy_updated")
            except PolicyConflict:
                return 409,dict(error="stale_revision",policy=self.registry.snapshot())
        return 404,dict(error="not_found")


def configured(policy_path, maintenance, analytics_path=None):
    """Explicit deployment opt-in; reuse the provisioned Access key cache.

    Configuration contains public issuer/audience/owner identity and account ID,
    never exchange credentials. It must be installed by the existing release
    process after the dashboard application's Access audience is verified.
    """
    from admin_mcp.enrollment_key_cache import load_keys
    config_path = Path("/etc/recover-dashboard/gold-v22-access.json")
    for path in (*reversed(config_path.parents),config_path):
        info = path.lstat()
        if info.st_uid!=0 or info.st_mode&0o022 or path.is_symlink():
            raise ValueError("protected_dashboard_access_configuration_required")
    config = read_json(config_path,8192)
    if (set(config)!={"issuer","audience","owner_subject","owner_email","account"}
            or maintenance is None or config["owner_email"]!=maintenance.owner_email
            or not isinstance(config["account"],str) or not config["account"].isdigit()):
        raise ValueError("existing_dashboard_owner_required")
    access = AccessBoundary(config["issuer"],config["audience"],[config["owner_subject"]],load_keys)
    registry = Registry(policy_path)
    registry.snapshot()  # Never initialize/recreate policy during HTTP startup.
    analytics = Analytics(analytics_path,config["account"]) if analytics_path else None
    session_authorized = None
    pin_path = os.environ.get("RECOVER_DASHBOARD_PIN_DB")
    if pin_path:
        # Reuse the deployed PIN store and middleware; never enroll or reset it.
        if not Path(pin_path).is_file() or Path(pin_path).is_symlink():
            raise ValueError("existing_pin_store_required")
        from tradebot.pin.pin_store import PinStore
        from tradebot.pin.middleware import allowed
        pin_store = PinStore(pin_path)
        session_authorized = lambda headers: allowed(pin_store,headers)
    return StrategyAPI(registry,maintenance,access,analytics,session_authorized=session_authorized)


def mount(base_handler, api, allowed_hosts=(), *, ui=None):
    """Extend the existing handler; all unrelated routes retain their behavior."""
    if api is None:
        return base_handler
    hosts = {"127.0.0.1","localhost",*allowed_hosts}
    page = None
    if ui is not None:
        path = Path(ui)
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError("compiled_strategy_page_required")
        page = path.read_bytes()
    class Handler(base_handler):
        def strategy_route(self, method, body=True):
            path = urlsplit(self.path).path
            is_page = page is not None and path=="/strategy-controls" and method=="GET"
            if not is_page and path!=PREFIX and not path.startswith(PREFIX+"/"):
                return False
            try:
                if self.headers.get("Host","").split(":")[0].lower() not in hosts:
                    raise PermissionError("invalid_host")
                if is_page:
                    api.authorize(self.headers,self.client_address[0])
                    self._headers(len(page),"text/html; charset=utf-8",200)
                    if body:
                        self.wfile.write(page)
                    return True
                payload = None
                if method=="POST":
                    if (self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length",[]))!=1
                            or self.headers.get("Content-Type")!="application/json"):
                        raise ValueError("invalid_body")
                    size = int(self.headers.get("Content-Length","0"))
                    if not 0<size<=2048:
                        raise ValueError("invalid_body")
                    payload = json.loads(self.rfile.read(size),object_pairs_hook=unique)
                code,result = api.dispatch(method,self.path,self.headers,self.client_address[0],payload)
            except PermissionError:
                code,result = 403,dict(error="forbidden")
            except (ValueError,TypeError,PolicyInvalid):
                code,result = 400,dict(error="invalid_request")
            except Exception:
                # UI/storage faults have no engine or global pause interface.
                code,result = 503,dict(error="strategy_service_unavailable",severity="warning")
            data = json.dumps(result,allow_nan=False,separators=(",",":")).encode()
            self._headers(len(data),"application/json; charset=utf-8",code)
            if body:
                self.wfile.write(data)
            return True

        def do_GET(self):
            if not self.strategy_route("GET"):
                super().do_GET()

        def do_HEAD(self):
            if not self.strategy_route("GET",False):
                super().do_HEAD()

        def do_POST(self):
            if not self.strategy_route("POST"):
                super().do_POST()
    return Handler
