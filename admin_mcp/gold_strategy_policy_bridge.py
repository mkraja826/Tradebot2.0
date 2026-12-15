import argparse, json, os, socket, socketserver, struct, sys
from pathlib import Path
SRC = "/opt/recover-dashboard/nexustrade-current/backend/src"
sys.path.insert(0, SRC)
from research.gold_v22.strategy_registry import Registry, PolicyConflict, PolicyInvalid
SOCKET = "/run/recover-strategy-policy-bridge/policy.sock"
DB = "/var/lib/recover-trading/gold-v2-mark-execution/strategy-policy.sqlite"
MAX_REQUEST = 8192
MAX_RESPONSE = 262144
V23_DB = "/var/lib/recover-trading/gold-v23-execution/settings.sqlite"
V23_CONFIG = "/etc/recover-trading/gold-v23-runtime.json"
V23_PACKAGE=None
def dispatch(reg, req, v23_registry=None):
    if not isinstance(req, dict): raise PolicyInvalid("invalid_request")
    op=req.get("op")
    if isinstance(op,str) and op.startswith("v23_"):
        if v23_registry is None:raise PolicyInvalid("v23_not_provisioned")
        try:
            if op=="v23_snapshot" and set(req)=={"op"}:return v23_registry.snapshot()
            if op=="v23_history" and set(req)=={"op","limit","before"}:
                return v23_registry.history(limit=req["limit"],before=req["before"])
            if op=="v23_change" and set(req)=={"op","family","mode","risk_percent","expected_revision","actor"}:
                return v23_registry.change(req["family"],req["mode"],req["risk_percent"],expected_revision=req["expected_revision"],actor=req["actor"])
            raise PolicyInvalid("unknown_operation")
        except ValueError as exc:
            if type(exc).__name__=="Conflict":raise PolicyConflict("stale_revision") from None
            raise PolicyInvalid("invalid_v23_policy_request") from None
    if op=="snapshot" and set(req)=={"op"}: return reg.snapshot()
    if op=="history" and set(req)=={"op","limit","before_revision"}:
        return reg.history(limit=req["limit"],before_revision=req["before_revision"])
    if op=="change" and set(req)=={"op","family","mode","expected_revision","actor"}:
        return reg.change(req["family"],req["mode"],expected_revision=req["expected_revision"],actor=req["actor"])
    raise PolicyInvalid("unknown_operation")
class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(10)
        try:
            _,uid,_=struct.unpack("3i",self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
            if uid!=os.getuid(): return
            raw=self.rfile.readline(MAX_REQUEST+1)
            if len(raw)>MAX_REQUEST or not raw.endswith(b"\n"): raise PolicyInvalid("invalid_request_size")
            result={"ok":True,"value":dispatch(self.server.registry,json.loads(raw),getattr(self.server,"v23_registry",None))}
        except PolicyConflict: result={"ok":False,"error":"conflict"}
        except (PolicyInvalid,ValueError,TypeError,KeyError): result={"ok":False,"error":"invalid"}
        except Exception: result={"ok":False,"error":"unavailable"}
        try:
            data=json.dumps(result,separators=(",",":")).encode()+b"\n"
            if len(data)>MAX_RESPONSE: data=b'{"ok":false,"error":"unavailable"}\n'
            self.wfile.write(data)
        except OSError: pass
class RemoteRegistry:
    def __init__(self,path):
        if str(path)!=DB: raise PolicyInvalid("unexpected_policy_path")
    def _call(self,op,**kw):
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
                s.settimeout(12);s.connect(SOCKET)
                s.sendall(json.dumps(dict(op=op,**kw),separators=(",",":")).encode()+b"\n")
                with s.makefile("rb") as f: raw=f.readline(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE or not raw.endswith(b"\n"): raise OSError("invalid_policy_response")
            obj=json.loads(raw)
            if obj.get("ok") is True: return obj["value"]
            if obj.get("error")=="conflict": raise PolicyConflict("stale_revision")
            if obj.get("error")=="invalid": raise PolicyInvalid("invalid_policy_request")
            raise OSError("policy_bridge_unavailable")
        except (PolicyConflict,PolicyInvalid): raise
        except (OSError,ValueError,KeyError,TypeError) as e: raise OSError("policy_bridge_unavailable") from e
    def snapshot(self): return self._call("snapshot")
    def history(self,*,limit=100,before_revision=None): return self._call("history",limit=limit,before_revision=before_revision)
    def change(self,family,mode,*,expected_revision,actor): return self._call("change",family=family,mode=mode,expected_revision=expected_revision,actor=actor)

def remote_v23_registry(account):
    """Same existing Unix socket/peer boundary; no dashboard DB write access."""
    from research.gold_v23.strategy_control import Registry as V23Registry,Invalid,Conflict
    class RemoteV23(V23Registry):
        def __init__(self):super().__init__(V23_DB,account=account,environment="delta_india_demo",symbol="XAUTUSD")
        def rpc(self,op,**kw):
            try:return RemoteRegistry(DB)._call("v23_"+op,**kw)
            except PolicyConflict:raise Conflict("stale_revision") from None
            except PolicyInvalid:raise Invalid("invalid_policy_request") from None
        def snapshot(self):return self.rpc("snapshot")
        def history(self,*,before=None,limit=50):return self.rpc("history",before=before,limit=limit)
        def change(self,family,mode,risk_percent,*,expected_revision,actor):
            return self.rpc("change",family=family,mode=mode,risk_percent=risk_percent,expected_revision=expected_revision,actor=actor)
        def initialize(self,**kw):raise Invalid("remote_policy_cannot_initialize")
    return RemoteV23()

def protected_bytes(path,limit=262144):
    """Reuse the existing protected-file ownership convention, not new auth."""
    import stat
    p=Path(path).absolute()
    for d in reversed((p,*p.parents)):
        st=d.lstat()
        if d.is_symlink() or st.st_uid!=0 or st.st_mode&0o022:raise PermissionError("protected_policy_source_required")
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>limit:raise PermissionError("bounded_protected_policy_source_required")
        raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError("oversize_policy_source")
    return raw

def v23_binding(package):
    """Read only the already root-provisioned release and public configuration."""
    import re,hashlib
    package=Path(package)
    if not re.fullmatch(r"/opt/recover-gold/releases/gold-v21-consolidated-[0-9a-f]{40}",str(package)):
        raise ValueError("fixed_signed_release_location_required")
    raw=protected_bytes(package/"gold-v23-runtime-manifest.json")
    manifest=json.loads(raw);config_raw=protected_bytes(V23_CONFIG,65536);config=json.loads(config_raw)
    if (manifest.get("source_commit")!=package.name[-40:] or manifest.get("environment")!="demo" or manifest.get("symbol")!="XAUTUSD"
        or manifest.get("configuration_sha256")!=hashlib.sha256(config_raw).hexdigest()
        or config.get("environment")!="delta_india_demo" or config.get("symbol")!="XAUTUSD"
        or not isinstance(config.get("account_id"),str) or not re.fullmatch("[1-9][0-9]*",config["account_id"])):
        raise ValueError("v23_public_binding_mismatch")
    return package,manifest,config

def load_v23_registry(package):
    import hashlib
    package,manifest,config=v23_binding(package)
    name="research/gold_v23/strategy_control.py";raw=protected_bytes(package/name,65536)
    if hashlib.sha256(raw).hexdigest()!=manifest["sha256"].get(name):raise ValueError("v23_registry_source_mismatch")
    namespace={"__name__":"_reviewed_v23_strategy_registry"}
    exec(compile(raw,"reviewed_v23_strategy_registry.py","exec"),namespace)
    reg=namespace["Registry"](V23_DB,account=config["account_id"],environment="delta_india_demo",symbol="XAUTUSD")
    reg.snapshot();return reg

def serve(v23_package=None):
    reg=Registry(DB);reg.snapshot()
    v23_reg=load_v23_registry(v23_package) if v23_package is not None else None
    if os.path.lexists(SOCKET): raise RuntimeError("unexpected_existing_socket")
    os.umask(0o077)
    with socketserver.UnixStreamServer(SOCKET,Handler) as srv:
        srv.registry=reg;srv.v23_registry=v23_reg;os.chmod(SOCKET,0o600)
        srv.serve_forever()
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--v23-package",default=V23_PACKAGE)
    serve(parser.parse_args().v23_package)
