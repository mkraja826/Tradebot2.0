"""M20: read-only analytics for the M17 demo XAUTUSD learning ledger.

No settings writes, execution authority, or broker verification. All aggregates
describe recorded closed episodes, not verified account-wide performance.
"""
from collections import Counter
from pathlib import Path
import sqlite3
from .contracts import finite
from .strategy_memory import APP_ID, SCHEMA, REGIMES, OWNERS, scope

VERSION="gold-v23-analytics.1"
EPS=1e-8
DAY=86400
IST=19800
LABELS={"cost_erosion","positive_peak_giveback","strategy_invalidation",
        "no_followthrough","protective_stop_loss","unclassified_loss"}

def validate_window(start,end,as_of,family=None,regime=None):
    if (any(type(v) is not int for v in (start,end,as_of))
        or not 0<=start<end or as_of<0 or end-start>366*DAY
        or start>as_of or end>as_of+DAY
        or (family is not None and family not in OWNERS)
        or (regime is not None and regime not in REGIMES)):
        raise ValueError("invalid_analytics_filter")

def near(a,b):
    return abs(a-b)<=max(1e-7,1e-9*max(abs(a),abs(b)))

class Aggregate:
    def __init__(self):
        self.n=self.wins=self.losses=self.flat=self.covered=self.positive_peaks=0
        self.net=self.gross=self.fees=self.funding=self.entry_fees=self.exit_fees=0.
        self.mfe=self.mae=self.rr=self.positive=self.negative=0.
        self.captured=self.peak=self.giveback=0.
        self.labels=Counter()
    def add(self,r):
        net=r["net"]
        self.n+=1
        self.wins+=net>0
        self.losses+=net<0
        self.flat+=net==0
        self.covered+=r["samples"]>0
        self.net+=net
        self.gross+=r["gross"]
        self.entry_fees+=r["entry_fee"]
        self.exit_fees+=r["exit_fee"]
        self.fees+=r["entry_fee"]+r["exit_fee"]
        self.funding+=r["funding"]
        self.mfe+=r["mfe"]
        self.mae+=r["mae"]
        self.rr+=net/r["risk"]
        self.positive+=max(0.,net)
        self.negative+=max(0.,-net)
        if r["peak_net"]>EPS:
            self.positive_peaks+=1
            self.peak+=r["peak_net"]
            self.captured+=net
        self.giveback+=max(0.,r["peak_net"]-net)
        if net<0:
            self.labels[r["label"] if r["label"] in LABELS else "unclassified_loss"]+=1
    def result(self):
        n=self.n
        return dict(trades=n,wins=self.wins,losses=self.losses,breakevens=self.flat,
            win_rate=self.wins/n if n else None,
            net_usd=self.net if n else None,gross_usd=self.gross if n else None,
            fees_usd=self.fees if n else None,entry_fees_usd=self.entry_fees if n else None,
            exit_fees_usd=self.exit_fees if n else None,funding_usd=self.funding if n else None,
            mean_mfe_usd=self.mfe/n if n else None,mean_mae_usd=self.mae/n if n else None,
            mean_net_r=self.rr/n if n else None,
            profit_factor=self.positive/self.negative if self.negative>EPS else None,
            profit_factor_status="defined" if self.negative>EPS else "no_losses" if n else "no_trades",
            peak_net_usd=self.peak if self.positive_peaks else None,
            positive_peak_trades=self.positive_peaks,
            capture_fraction=self.captured/self.peak if self.peak>EPS else None,
            giveback_usd=self.giveback if n else None,
            trades_with_quotes=self.covered,quote_coverage=self.covered/n if n else None,
            loss_counts=dict(sorted(self.labels.items())))

def valid_row(r):
    nums=("net","gross","risk","mfe","mae","peak_net","entry_fee","exit_fee",
          "funding","entry_fill","exit_fill","contract_units")
    try:
        return (r["family"] in OWNERS and r["version"]==OWNERS[r["family"]]
            and r["regime"] in REGIMES and type(r["side"]) is int and r["side"] in (-1,1)
            and type(r["contracts"]) is int and r["contracts"]>0
            and type(r["samples"]) is int and r["samples"]>=0
            and type(r["closed_at"]) is int and type(r["opened_at"]) is int
            and 0<=r["opened_at"]<=r["closed_at"]
            and finite(*(r[k] for k in nums))
            and min(r["risk"],r["entry_fill"],r["exit_fill"],r["contract_units"])>0
            and min(r["mfe"],r["mae"],r["entry_fee"],r["exit_fee"])>=0
            and finite(r["net"]/r["risk"],r["contracts"]*r["contract_units"]*
                       (r["exit_fill"]-r["entry_fill"])))
    except (ValueError,TypeError,ArithmeticError):
        return False

def warnings_for(r):
    issues=[]
    gross=r["side"]*(r["exit_fill"]-r["entry_fill"])*r["contracts"]*r["contract_units"]
    if not near(gross,r["gross"]): issues.append("gross_fill_mismatch")
    if not near(r["gross"]-r["entry_fee"]-r["exit_fee"]-r["funding"],r["net"]):
        issues.append("net_cost_mismatch")
    if (r["mfe"]+EPS<max(0.,r["gross"]) or r["mae"]+EPS<max(0.,-r["gross"])
        or r["peak_net"]+EPS<r["net"]): issues.append("excursion_mismatch")
    if ((r["net"]>0 and r["label"]!="win") or (r["net"]==0 and r["label"]!="breakeven")
        or (r["net"]<0 and r["label"] not in LABELS)): issues.append("loss_label_mismatch")
    if r["samples"]==0: issues.append("no_quote_samples")
    return issues

class Analytics:
    def __init__(self,path,*,account_id,environment,symbol):
        self.account=scope(account_id,environment,symbol)
        self.path=Path(path).absolute()
    def report(self,*,start,end,as_of,family=None,regime=None):
        validate_window(start,end,as_of,family,regime)
        if self.path.is_symlink() or not self.path.is_file():
            raise OSError("learning_ledger_unavailable")
        # Never use M17 Ledger constructor, which can create a file.
        db=sqlite3.connect(self.path.as_uri()+"?mode=ro",uri=True,timeout=5)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            if (db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID
                or db.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA):
                raise ValueError("foreign_or_unsupported_ledger")
            row=db.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()
            if row is None or tuple(row)!=(self.account,"delta_india_demo","XAUTUSD"):
                raise ValueError("ledger_scope_mismatch")
            clauses=["closed_at>=?","closed_at<?","closed_at<=?"]
            args=[start,end,as_of]
            if family is not None: clauses.append("family=?");args.append(family)
            if regime is not None: clauses.append("regime=?");args.append(regime)
            rows=db.execute("SELECT family,version,regime,side,opened_at,closed_at,net,gross,risk,"
                "mfe,mae,peak_net,entry_fee,exit_fee,funding,samples,label,entry_fill,exit_fill,"
                "contracts,contract_units FROM learning WHERE "+" AND ".join(clauses)+
                " ORDER BY closed_at,trade_id",args)
            total=Aggregate()
            families={k:Aggregate() for k in OWNERS if family is None or k==family}
            groups={}
            daily={}
            warnings=Counter()
            skipped=0
            for r in rows:
                if not valid_row(r):
                    skipped+=1
                    warnings["invalid_record_excluded"]+=1
                    continue
                for issue in warnings_for(r): warnings[issue]+=1
                # Preserve recorded P&L when fields disagree; do not silently
                # replace it with an inferred exchange result.
                total.add(r)
                families[r["family"]].add(r)
                group=(r["family"],r["version"],r["regime"])
                groups.setdefault(group,Aggregate()).add(r)
                day=((r["closed_at"]+IST)//DAY)*DAY-IST
                daily.setdefault(day,Aggregate()).add(r)
            return dict(version=VERSION,environment="delta_india_demo",symbol="XAUTUSD",
                currency="USD",source="m17_closed_trade_ledger",as_of=as_of,start=start,end=end,
                family=family,regime=regime,timezone="Asia/Kolkata",
                status="warnings" if warnings else "available" if total.n else "no_records",
                coverage="recorded_closed_episodes_only",skipped_records=skipped,
                execution_effect="none",runtime_connected=False,
                totals=total.result(),strategies=[dict(family=k,version=OWNERS[k],**v.result()) for k,v in families.items()],
                regimes=[dict(family=k[0],version=k[1],regime=k[2],**v.result()) for k,v in sorted(groups.items())],
                daily=[dict(day_start=t,**v.result()) for t,v in sorted(daily.items())],
                warnings=[dict(code=k,count=v,severity="warning") for k,v in sorted(warnings.items())])
        finally:
            db.close()

