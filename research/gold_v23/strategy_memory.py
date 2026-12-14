"""M17 compact offline learning ledger for one explicitly named demo account.

Only closed fixed-quantity M15 episodes are persisted. One scalar row per trade;
no quote streams, candle copies, broker access, automatic tuning or orders.
"""
from dataclasses import dataclass
from pathlib import Path
import json
import os
import sqlite3
from .contracts import finite
from .arbitration import Candidate, consistent
from .market_features import Features, classify
from .profit_retention import Episode, metrics, OWNERS
from .loss_recovery import Review, SetupKey, Memory, review, valid_memory

VERSION="gold-v23-strategy-memory.1"
APP_ID=0x47563233
SCHEMA=1
REGIMES=("trend","range","compression","expansion","mixed")
EPS=1e-8

DDL="""CREATE TABLE learning (
 trade_id TEXT PRIMARY KEY, family TEXT NOT NULL, version TEXT NOT NULL,
 side INTEGER NOT NULL CHECK(side IN (-1,1)), setup_identity TEXT NOT NULL,
 boundary INTEGER NOT NULL, opened_at INTEGER NOT NULL, closed_at INTEGER NOT NULL,
 regime TEXT NOT NULL CHECK(regime IN ('trend','range','compression','expansion','mixed')),
 trend_side INTEGER NOT NULL, thin_liquidity INTEGER NOT NULL,
 opening_sessions TEXT NOT NULL, net REAL NOT NULL, gross REAL NOT NULL,
 risk REAL NOT NULL CHECK(risk>0), label TEXT NOT NULL, exit_reason TEXT NOT NULL,
 samples INTEGER NOT NULL CHECK(samples>=0), mfe REAL NOT NULL CHECK(mfe>=0),
 mae REAL NOT NULL CHECK(mae>=0), peak_net REAL NOT NULL,
 entry_fee REAL NOT NULL, exit_fee REAL NOT NULL, funding REAL NOT NULL,
 planned_entry REAL NOT NULL, initial_stop REAL NOT NULL, initial_target REAL NOT NULL,
 entry_fill REAL NOT NULL, exit_fill REAL NOT NULL, contracts INTEGER NOT NULL,
 contract_units REAL NOT NULL, entry_atr REAL NOT NULL, planned_net_reward REAL NOT NULL,
 CHECK(boundary<=opened_at AND opened_at<=closed_at)
) WITHOUT ROWID"""
COLS=("trade_id","family","version","side","setup_identity","boundary","opened_at",
      "closed_at","regime","trend_side","thin_liquidity","opening_sessions","net",
      "gross","risk","label","exit_reason","samples","mfe","mae","peak_net",
      "entry_fee","exit_fee","funding","planned_entry","initial_stop","initial_target",
      "entry_fill","exit_fill","contracts","contract_units","entry_atr","planned_net_reward")

@dataclass(frozen=True)
class Summary:
    family: str
    version: str
    regime: str
    trades: int
    wins: int
    losses: int
    breakevens: int
    net_usd: float
    gross_usd: float
    fees_usd: float
    funding_usd: float
    mean_mfe_usd: float
    mean_mae_usd: float
    mean_net_r: float
    profit_factor: float|None
    capture_fraction: float|None
    giveback_usd: float
    trades_with_quotes: int
    loss_counts: tuple[tuple[str,int],...]

def scope(account_id,environment,symbol):
    if (environment!="delta_india_demo" or symbol!="XAUTUSD"
        or not isinstance(account_id,str) or not account_id.strip()
        or len(account_id)>128):
        raise ValueError("invalid_demo_scope")
    return account_id

def build_row(ep:Episode,c:Candidate,f:Features):
    try:
        matched=(isinstance(f,Features) and f.valid() and isinstance(ep,Episode)
                 and isinstance(c,Candidate) and consistent(c,f) and f.as_of<=ep.opened_at)
    except (ValueError,TypeError,AttributeError,ArithmeticError):
        matched=False
    if not matched:
        raise ValueError("invalid_entry_snapshot")
    r=review(ep,c,environment="delta_india_demo",symbol="XAUTUSD")
    m=metrics(ep)
    if (not finite(m.mfe_usd,m.mae_usd,m.peak_net_usd,r.gross_usd,r.net_usd,
                   ep.entry_fee_usd,ep.last_exit_cost_usd,ep.last_funding_usd)
        or not finite(ep.plan.entry,ep.plan.stop,ep.plan.target,ep.plan.atr,ep.plan.net_reward_usd,ep.contract_units)
        or min(ep.plan.entry,ep.plan.stop,ep.plan.target,ep.plan.atr,ep.plan.net_reward_usd,ep.contract_units)<=0
        or type(ep.plan.contracts) is not int or ep.plan.contracts<1
        or min(m.mfe_usd,m.mae_usd,ep.entry_fee_usd,ep.last_exit_cost_usd)<0
        or m.mfe_usd+EPS<max(0,r.gross_usd) or m.mae_usd+EPS<max(0,-r.gross_usd)
        or m.peak_net_usd<r.net_usd-EPS):
        raise ValueError("invalid_excursion_evidence")
    reg=classify(f)
    return (r.trade_id,r.setup.family,r.setup.version,r.setup.side,
        json.dumps(r.setup.identity,separators=(",",":")),c.boundary,r.opened_at,
        r.closed_at,reg.primary,reg.trend_side,int(reg.thin_liquidity),
        json.dumps(reg.active_openings,separators=(",",":")),r.net_usd,r.gross_usd,
        r.initial_risk_usd,r.label,r.exit_reason,r.quote_samples,m.mfe_usd,m.mae_usd,
        m.peak_net_usd,ep.entry_fee_usd,ep.last_exit_cost_usd,ep.last_funding_usd,
        ep.plan.entry,ep.plan.stop,ep.plan.target,ep.fill,ep.last_exit_price,
        ep.plan.contracts,ep.contract_units,ep.plan.atr,ep.plan.net_reward_usd)

class Ledger:
    """Explicit file, one caller-supplied account scope; no default live path.

    Existing files must already carry this application's schema/version and
    account metadata. No migrations or changes to foreign SQLite databases.
    SQLite default rollback journal and FULL synchronous commits provide
    transaction recovery; no unbounded WAL or copied observations.
    """
    def __init__(self,path,*,account_id:str,environment:str,symbol:str):
        self.account_id=scope(account_id,environment,symbol)
        p=Path(path).absolute()
        if p.is_symlink() or not p.parent.is_dir():
            raise ValueError("invalid_ledger_path")
        created=False
        try:
            fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
            os.close(fd)
            created=True
        except FileExistsError:
            if not p.is_file() or p.is_symlink():
                raise ValueError("invalid_ledger_path")
        self.db=sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=5)
        self.db.row_factory=sqlite3.Row
        try:
            if created:
                with self.db:
                    self.db.execute("BEGIN IMMEDIATE")
                    self.db.execute(DDL)
                    self.db.execute("CREATE TABLE scope (id INTEGER PRIMARY KEY CHECK(id=1), account TEXT NOT NULL, environment TEXT NOT NULL, symbol TEXT NOT NULL)")
                    self.db.execute("INSERT INTO scope VALUES (1,?,?,?)",(account_id,environment,symbol))
                    self.db.execute("CREATE INDEX learning_time ON learning(closed_at,trade_id)")
                    self.db.execute("CREATE INDEX learning_group ON learning(family,version,regime,closed_at)")
                    self.db.execute(f"PRAGMA application_id={APP_ID}")
                    self.db.execute(f"PRAGMA user_version={SCHEMA}")
            else:
                if (self.db.execute("PRAGMA application_id").fetchone()[0]!=APP_ID
                    or self.db.execute("PRAGMA user_version").fetchone()[0]!=SCHEMA):
                    raise ValueError("foreign_or_unsupported_database")
                row=self.db.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()
                if row is None or tuple(row)!=(account_id,environment,symbol):
                    raise ValueError("ledger_scope_mismatch")
            self.db.execute("PRAGMA synchronous=FULL")
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()

    def record(self,ep:Episode,c:Candidate,f:Features)->str:
        """Exact retry is idempotent; conflicting reuse never overwrites evidence."""
        values=build_row(ep,c,f)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old=self.db.execute("SELECT "+",".join(COLS)+" FROM learning WHERE trade_id=?",
                                (values[0],)).fetchone()
            if old is not None:
                if tuple(old)!=values:
                    raise ValueError("conflicting_trade_id")
                return "already_recorded"
            self.db.execute("INSERT INTO learning ("+",".join(COLS)+") VALUES ("+
                            ",".join("?" for _ in COLS)+")",values)
        return "recorded"

    def _where(self,as_of,family=None,regime=None):
        if type(as_of) is not int or as_of<0:
            raise ValueError("invalid_as_of")
        if family is not None and family not in OWNERS:
            raise ValueError("unknown_family")
        if regime is not None and regime not in REGIMES:
            raise ValueError("unknown_regime")
        clauses=["closed_at<=?"]
        args=[as_of]
        if family is not None:
            clauses.append("family=?")
            args.append(family)
        if regime is not None:
            clauses.append("regime=?")
            args.append(regime)
        return " AND ".join(clauses),args

    def trade_record(self,trade_id:str,*,as_of:int):
        """Return compact closed-trade evidence, not a full market replay."""
        where,args=self._where(as_of)
        if not isinstance(trade_id,str) or not trade_id.strip():
            raise ValueError("invalid_trade_id")
        row=self.db.execute("SELECT "+",".join(COLS)+" FROM learning WHERE "+where+
                            " AND trade_id=?",args+[trade_id]).fetchone()
        if row is None:
            return None
        result=dict(row)
        result["setup_identity"]=json.loads(result["setup_identity"])
        result["opening_sessions"]=tuple(json.loads(result["opening_sessions"]))
        return result

    def recover_memory(self,*,as_of:int,family:str|None=None)->Memory:
        """Restore M16 records from completed history only; no look-ahead."""
        where,args=self._where(as_of,family)
        rows=self.db.execute("SELECT trade_id,family,version,side,setup_identity,opened_at,"
            "closed_at,net,gross,risk,label,exit_reason,samples FROM learning WHERE "+where+
            " ORDER BY closed_at,trade_id",args)
        reviews=tuple(Review(r["trade_id"],SetupKey(r["family"],r["version"],r["side"],
            json.loads(r["setup_identity"])),r["opened_at"],r["closed_at"],r["net"],r["gross"],
            r["risk"],r["label"],r["exit_reason"],r["samples"]) for r in rows)
        m=Memory(reviews)
        if not valid_memory(m):
            raise ValueError("invalid_recovered_memory")
        return m

    def summaries(self,*,as_of:int,family:str|None=None,regime:str|None=None,by_regime:bool=True)->tuple[Summary,...]:
        """SQL aggregation by strategy/version/entry regime; no raw quote reload."""
        where,args=self._where(as_of,family,regime)
        if type(by_regime) is not bool:
            raise ValueError("invalid_grouping")
        group="family,version,regime" if by_regime else "family,version"
        selection=group if by_regime else group+", 'all' AS regime"
        # Both queries must see the same committed snapshot.
        self.db.execute("BEGIN")
        try:
            rows=self.db.execute(f"""SELECT {selection}, COUNT(*) AS n,
                SUM(net>0) AS wins,SUM(net<0) AS losses,SUM(net=0) AS flat,
                SUM(net) AS net,SUM(gross) AS gross,SUM(entry_fee+exit_fee) AS fees,
                SUM(funding) AS funding,AVG(mfe) AS mfe,AVG(mae) AS mae,AVG(net/risk) AS rr,
                SUM(CASE WHEN net>0 THEN net ELSE 0 END) AS positive,
                SUM(CASE WHEN net<0 THEN -net ELSE 0 END) AS negative,
                SUM(CASE WHEN peak_net>1e-8 THEN net ELSE 0 END) AS captured,
                SUM(CASE WHEN peak_net>1e-8 THEN peak_net ELSE 0 END) AS peak,
                SUM(MAX(0,peak_net-net)) AS giveback,SUM(samples>0) AS covered
                FROM learning WHERE {where} GROUP BY {group} ORDER BY {group}""",args).fetchall()
            labels={}
            for row in self.db.execute(f"""SELECT {selection},label,COUNT(*) AS n FROM learning
                 WHERE {where} AND net<0 GROUP BY {group},label ORDER BY label""",args):
                labels.setdefault((row["family"],row["version"],row["regime"]),[]).append((row["label"],row["n"]))
            out=[]
            for r in rows:
                k=(r["family"],r["version"],r["regime"])
                out.append(Summary(*k,r["n"],r["wins"],r["losses"],r["flat"],r["net"],r["gross"],
                    r["fees"],r["funding"],r["mfe"],r["mae"],r["rr"],
                    r["positive"]/r["negative"] if r["negative"]>EPS else None,
                    r["captured"]/r["peak"] if r["peak"]>EPS else None,
                    r["giveback"],r["covered"],tuple(labels.get(k,[]))))
            return tuple(out)
        finally:
            self.db.rollback()

    def integrity_ok(self)->bool:
        return [tuple(r) for r in self.db.execute("PRAGMA quick_check")]==[("ok",)]

