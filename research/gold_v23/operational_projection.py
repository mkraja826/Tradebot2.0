"""Read-only execution journal projection, never mix with M17 shadow ledger."""
from contextlib import closing
from urllib.parse import urlsplit,parse_qs
import json,sqlite3,time
from pathlib import Path
from .demo_execution import Journal,OWNERS
from .execution_contract import Scope
from .contracts import finite
from . import loss_recovery as lr,shadow_trading as sh
from .operational_readiness import auth_contract
from .strategy_analytics import validate_window
from .execution_contract import warning

PREFIX="/api/gold/v23/operational"
VERSION="gold-v23-operational-projection.1"
PAGE="/gold-v23"
ASSETS={PAGE:("gold.html","text/html; charset=utf-8"),PAGE+".js":("gold.js","application/javascript; charset=utf-8"),PAGE+".css":("gold.css","text/css; charset=utf-8")}

def report(journal,*,start,end,as_of,family=None):
    validate_window(start,end,as_of,family=family)
    if not isinstance(journal,Journal):raise ValueError("journal_required")
    warnings=[];rows=[];undated=0;backlog=0;pending_rows=[];latencies=[]
    with closing(journal.connect(True)) as db:
        db.execute("BEGIN")
        state=journal.state(db);o=state["owner"]
        runtime=state.get("runtime_status")
        if not isinstance(runtime,dict) or type(runtime.get("observed_at")) is not int or not 0<=as_of-runtime["observed_at"]<=60:
            runtime=None;warnings.append(warning("operational_runtime_not_fresh"))
        movements=[]
        for kind,status,raw in db.execute("SELECT kind,status,payload FROM commands ORDER BY rowid DESC LIMIT 100"):
            body=sh.loads(raw)
            if not isinstance(body,dict) or body.get("family") not in OWNERS:continue
            if family and body["family"]!=family:continue
            if type(body.get("at")) is not int or not start<=body["at"]<end or body["at"]>as_of:continue
            old=body.get("position_key",[])
            movements.append(dict(family=body["family"],at=body["at"],action=kind,status=status,reason=body.get("reason"),
                before_stop=old[3] if len(old)>4 else None,before_target=old[4] if len(old)>4 else None,
                proposed_stop=body.get("stop"),proposed_target=body.get("target"),
                exchange_observed=status=="resolved"))
        for (raw,) in db.execute("SELECT payload FROM closed ORDER BY rowid"):
            try:
                r=sh.loads(raw);f=r["family"]
                if f not in OWNERS or r["version"]!=OWNERS[f]:raise ValueError("unknown_owner")
                if family and f!=family:continue
                pending=r.get("accounting_backlog") or {}
                closed=r.get("closed_observed_at");exit_at=r.get("exchange_exit_at")
                if pending.get("status")=="pending":
                    backlog+=1
                    if closed is not None and start<=closed<end and closed<=as_of:
                        pending_rows.append(dict(family=f,recognized_at=closed,
                            status=r.get("accounting_status","attribution_pending"),gross_usd=r.get("gross_usd")))
                if exit_at is not None and closed is not None and start<=exit_at<end and exit_at<=closed<=as_of:
                    latencies.append(closed-exit_at)
                x=r.get("review")
                # Bridge deliberately lacks reliable close times on unknown
                # attribution records. Never place those rows in a date bucket.
                if x is None:
                    if (pending.get("status")=="resolved" and exit_at is not None and
                        start<=exit_at<end and exit_at<=as_of and pending["resolved_at"]<=as_of):
                        net,gross=r["net_usd"],r["gross_usd"];fee=r["entry_fee"]+r["exit_fees"]
                        if not finite(net,gross,fee,r["funding_paid"]) or abs(net-(gross-fee-r["funding_paid"]))>1e-7:
                            raise ValueError("pnl_mismatch")
                        rows.append(dict(family=f,version=r["version"],side=pending["side"],closed_at=exit_at,
                            entry_at=r["exchange_entry_at"],entry_price=r["entry_price"],exit_price=r["exit_price"],
                            contracts=r["filled"],net_usd=net,gross_usd=gross,fees_usd=fee,funding_usd=r["funding_paid"],
                            accounting="verified_as_observed",exit_reason=r.get("exit_reason") or "unclassified",
                            initial_planned_risk_usd=None,mfe_usd=None,mae_usd=None,profit_capture=None,loss_label=None))
                    undated+=r["status"]=="flat_attribution_unverified" and exit_at is None
                    continue
                if not lr.valid_review(x) or x.setup.family!=f or x.trade_id!=r["entry_id"] or (r["status"]!="closed" and pending.get("status")!="resolved"):
                    raise ValueError("invalid_review")
                when=exit_at if exit_at is not None else x.closed_at
                if not start<=when<end or max(when,x.closed_at)>as_of:continue
                net,gross=x.net_usd,x.gross_usd
                fee,fund=r["entry_fee"]+r["exit_fees"],r["funding_paid"]
                if not finite(net,gross,fee,fund,r["net_usd"]) or fee<0 or abs(net-(gross-fee-fund))>1e-7 or abs(net-r["net_usd"])>1e-7:
                    raise ValueError("pnl_mismatch")
                rows.append(dict(family=f,version=x.setup.version,side=x.setup.side,closed_at=when,
                    time_source="exchange" if exit_at is not None else "journal",accounting="verified_as_observed",
                    entry_at=r.get("exchange_entry_at"),entry_price=r.get("entry_price"),exit_price=r.get("exit_price"),
                    contracts=r.get("filled"),leverage=r.get("leverage"),estimated_margin_usd=r.get("estimated_margin_usd"),
                    initial_stop=r.get("initial_stop"),initial_target=r.get("initial_target"),
                    final_stop=r.get("final_stop"),final_target=r.get("final_target"),
                    net_usd=net,gross_usd=gross,fees_usd=fee,funding_usd=fund,loss_label=x.label,
                    exit_reason=x.exit_reason,initial_planned_risk_usd=x.initial_risk_usd,
                    mfe_usd=None,mae_usd=None,profit_capture=None))
            except (KeyError,ValueError,TypeError,ArithmeticError,AttributeError):
                warnings.append(warning("operational_learning_record_discrepancy"))
        pos=None
        if o:
            p=o["plan"]
            if family is None or p.family==family:
                pos=dict(family=p.family,version=p.version,side=p.side,contracts=o["owned_qty"],
                    entry_fill=o["fill"],stop=o["stop"],target=o["target"],extensions=o["extensions"],
                    terminal_entry=o["entry_terminal"],last_observed_at=state["last_at"],
                    pending_command=journal.pending(db) is not None,unrealized_net_usd=None)
                ep=o.get("retention_episode")
                if ep is not None:
                    pos["retention"]=dict(samples=ep.samples,last_at=ep.last_at,mfe_usd=ep.mfe_usd,mae_usd=ep.mae_usd,
                        estimated_exit_net_usd=ep.current_net_usd,peak_estimated_net_usd=ep.peak_net_usd,
                        source="observed_executable_quotes_with_estimated_exit_fees")
    if undated:warnings.append(dict(code="undated_attribution_warning",severity="warning",count=undated))
    summaries=[]
    for f in OWNERS:
        if family and f!=family:continue
        subset=[r for r in rows if r["family"]==f];n=len(subset)
        wins=sum(r["net_usd"]>0 for r in subset)
        losses=sum(r["net_usd"]<0 for r in subset)
        positive=sum(max(0,r["net_usd"]) for r in subset)
        negative=sum(max(0,-r["net_usd"]) for r in subset)
        summaries.append(dict(family=f,trades=n,wins=wins,losses=losses,win_rate=wins/n if n else None,
            net_usd=sum(r["net_usd"] for r in subset) if n else None,
            fees_usd=sum(r["fees_usd"] for r in subset) if n else None,
            profit_factor=positive/negative if negative>0 else None,
            mean_mfe_usd=None,mean_mae_usd=None))
    return dict(version=VERSION,source="execution_journal_supplied_broker_evidence",broker_independently_verified=False,
        strategies=summaries,trades=rows,position=pos,accounting_pending=backlog,
        pending=pending_rows,closure_latency_seconds=latencies[-100:],undated_unattributed=undated,warnings=warnings,
        runtime_connected=runtime is not None,runtime=runtime,movements=movements,execution_effect="none")

class ReadOnlyJournal(Journal):
    """Dashboard view cannot initialize or open a writable execution database."""
    def __init__(self,path,scope):
        self.path=Path(path).absolute();self.scope=scope
        if (not isinstance(scope,Scope) or not scope.valid() or not self.path.name.startswith("v23-execution-")
            or self.path.suffix!=".sqlite" or not self.path.is_file() or any(p.is_symlink() for p in (self.path,*self.path.parents))):
            raise ValueError("existing_scoped_execution_journal_required")
        with closing(self.connect()) as db:self.state(db)
    def connect(self,readonly=True):return super().connect(True)

class API:
    def __init__(self,journal,existing_api,*,clock=time.time):
        if auth_contract(existing_api)["status"]!="compatible":raise ValueError("existing_auth_required")
        self.journal=journal;self.existing_api=existing_api;self.clock=clock
    def dispatch(self,method,target,headers,peer):
        if not self.existing_api.authorize(headers,peer):raise PermissionError("owner_required")
        u=urlsplit(target)
        if u.path!=PREFIX:return 404,dict(error="not_found")
        if method!="GET":return 405,dict(error="read_only",execution_effect="none")
        q=parse_qs(u.query,keep_blank_values=True)
        if not {"start","end"}<=set(q) or set(q)-{"start","end","family"} or any(len(v)!=1 for v in q.values()):
            raise ValueError("invalid_query")
        return 200,report(self.journal,start=int(q["start"][0]),end=int(q["end"][0]),as_of=int(self.clock()),family=q.get("family",[None])[0])

def mount(base,api,allowed_hosts=()):
    assets={}
    root=Path(__file__).with_name("operational_ui")
    for route,(name,mime) in ASSETS.items():
        p=root/name
        if p.is_symlink() or not p.is_file() or p.stat().st_size>65536:raise ValueError("invalid_operational_asset")
        assets[route]=(p.read_bytes(),mime)
    hosts={"localhost","127.0.0.1",*(x.lower() for x in allowed_hosts)}
    class Handler(base):
        def operational_route(self,method,body=True):
            path=urlsplit(self.path).path
            if path!=PREFIX and path not in assets:return False
            mime="application/json; charset=utf-8"
            try:
                if len(self.headers.get_all("Host",[]))!=1 or self.headers.get("Host","").split(":")[0].lower() not in hosts:
                    raise PermissionError("invalid_host")
                if path in assets:
                    if not api.existing_api.authorize(self.headers,self.client_address[0]):raise PermissionError("owner_required")
                    if method!="GET":code,raw=405,b'{"error":"read_only"}'
                    else:code=200;raw,mime=assets[path]
                else:
                    code,data=api.dispatch(method,self.path,self.headers,self.client_address[0])
                    raw=json.dumps(data,allow_nan=False,separators=(",",":")).encode()
            except PermissionError:code,raw=403,b'{"error":"forbidden"}'
            except (ValueError,TypeError,OverflowError):code,raw=400,b'{"error":"invalid_request"}'
            except (OSError,sqlite3.Error,AttributeError):code,raw=503,b'{"error":"projection_unavailable","severity":"warning","execution_effect":"none"}'
            self._headers(len(raw),mime,code)
            if body:self.wfile.write(raw)
            return True
        def do_GET(self):
            if not self.operational_route("GET"):super().do_GET()
        def do_HEAD(self):
            if not self.operational_route("GET",False):super().do_HEAD()
        def do_POST(self):
            if not self.operational_route("POST"):super().do_POST()
    return Handler


def mount_dashboard(base,journal,registry,existing_api,allowed_hosts=(),*,clock=time.time):
    """Compose existing policy/CSRF/PIN and reporting; no new listener or login."""
    from .control_api import ControlAPI,mount as mount_controls
    if registry.account!=journal.scope.account_id:raise ValueError("dashboard_account_mismatch")
    controls=ControlAPI(registry,existing_api)
    return mount(mount_controls(base,controls,allowed_hosts),API(journal,existing_api,clock=clock),allowed_hosts)
