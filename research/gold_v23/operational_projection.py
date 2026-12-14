"""Read-only execution journal projection, never mix with M17 shadow ledger."""
from contextlib import closing
from urllib.parse import urlsplit,parse_qs
import json,sqlite3,time
from .demo_execution import Journal,OWNERS
from .contracts import finite
from . import loss_recovery as lr,shadow_trading as sh
from .operational_readiness import auth_contract
from .strategy_analytics import validate_window
from .execution_contract import warning

PREFIX="/api/gold/v23/operational"
VERSION="gold-v23-operational-projection.1"

def report(journal,*,start,end,as_of,family=None):
    validate_window(start,end,as_of,family=family)
    if not isinstance(journal,Journal):raise ValueError("journal_required")
    warnings=[];rows=[];undated=0
    with closing(journal.connect(True)) as db:
        db.execute("BEGIN")
        state=journal.state(db);o=state["owner"]
        for (raw,) in db.execute("SELECT payload FROM closed ORDER BY rowid"):
            try:
                r=sh.loads(raw);f=r["family"]
                if f not in OWNERS or r["version"]!=OWNERS[f]:raise ValueError("unknown_owner")
                if family and f!=family:continue
                x=r.get("review")
                # Bridge deliberately lacks reliable close times on unknown
                # attribution records. Never place those rows in a date bucket.
                if x is None:
                    undated+=r["status"]=="flat_attribution_unverified"
                    continue
                if not lr.valid_review(x) or x.setup.family!=f or x.trade_id!=r["entry_id"] or r["status"]!="closed":
                    raise ValueError("invalid_review")
                if not start<=x.closed_at<end or x.closed_at>as_of:continue
                net,gross=x.net_usd,x.gross_usd
                fee,fund=r["entry_fee"]+r["exit_fees"],r["funding_paid"]
                if not finite(net,gross,fee,fund,r["net_usd"]) or fee<0 or abs(net-(gross-fee-fund))>1e-7 or abs(net-r["net_usd"])>1e-7:
                    raise ValueError("pnl_mismatch")
                rows.append(dict(family=f,version=x.setup.version,side=x.setup.side,closed_at=x.closed_at,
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
        strategies=summaries,trades=rows,position=pos,undated_unattributed=undated,warnings=warnings,
        runtime_connected=False,execution_effect="none")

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
    hosts={"localhost","127.0.0.1",*(x.lower() for x in allowed_hosts)}
    class Handler(base):
        def operational_route(self,method,body=True):
            if urlsplit(self.path).path!=PREFIX:return False
            try:
                if len(self.headers.get_all("Host",[]))!=1 or self.headers.get("Host","").split(":")[0].lower() not in hosts:
                    raise PermissionError("invalid_host")
                code,data=api.dispatch(method,self.path,self.headers,self.client_address[0])
                raw=json.dumps(data,allow_nan=False,separators=(",",":")).encode()
            except PermissionError:code,raw=403,b'{"error":"forbidden"}'
            except (ValueError,TypeError,OverflowError):code,raw=400,b'{"error":"invalid_request"}'
            except (OSError,sqlite3.Error,AttributeError):code,raw=503,b'{"error":"projection_unavailable","severity":"warning","execution_effect":"none"}'
            self._headers(len(raw),"application/json; charset=utf-8",code)
            if body:self.wfile.write(raw)
            return True
        def do_GET(self):
            if not self.operational_route("GET"):super().do_GET()
        def do_HEAD(self):
            if not self.operational_route("GET",False):super().do_HEAD()
        def do_POST(self):
            if not self.operational_route("POST"):super().do_POST()
    return Handler
