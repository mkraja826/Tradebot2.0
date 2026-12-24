"""Run once as recovertrading. Never reads exchange credentials or writes a database."""
import sqlite3
from contextlib import closing
import hashlib
import json
import sys
import time
from pathlib import Path

COMMIT = "6ea6a867a0a7862a5a4ce92007cd5859e5f61b77"
MANIFEST = "ade758ea48f7da3b80dd136b7f3ba21c99936ed7643efd260b04fa4fb1cab4f3"
ROOT = Path("/opt/recover-gold/releases/gold-v21-consolidated-" + COMMIT)
EXPORT = Path("/var/lib/recover-dashboard-current")


def pick(d, fields):
    return {k: d[k] for k in fields.split() if k in d}


def optional(path):
    try:
        if path.is_symlink() or path.stat().st_size > 8_000_000:
            return {}
        d = json.loads(path.read_bytes())
        return d if type(d) == dict else {}
    except (OSError, ValueError):
        return {}


def ancillary(scope,root):
    learning=shadow=None
    try:
        uri=(root/"v23-learning-operational.sqlite").as_uri()+"?mode=ro"
        with closing(sqlite3.connect(uri,uri=True,timeout=.2)) as db:
            if db.execute("SELECT account,environment,symbol FROM scope WHERE id=1").fetchone()==(scope.account_id,scope.environment,scope.symbol):
                learning={k:dict(records=n,latest_close=t) for k,n,t in
                          db.execute("SELECT family,count(*),max(closed_at) FROM learning GROUP BY family")}
    except sqlite3.Error:
        pass
    try:
        with closing(sqlite3.connect("file:/var/lib/recover-gold-six-shadow/ledger.sqlite?mode=ro",uri=True,timeout=.2)) as db:
            rec=json.loads(db.execute("SELECT payload FROM checkpoint WHERE id=1").fetchone()[0])
            shadow=dict(scope="historical_gold_shadow",bar=rec["bar"],active=rec["active"],
                        books={name:pick(rec["books"][name],"cash qty closed") for name in ("starter","six_slot")})
    except (sqlite3.Error,KeyError,ValueError,TypeError):
        pass
    return learning,shadow


def legacy(scope):
    """Bind the previous intelligence export to its original demo journal."""
    try:
        uri="file:/var/lib/recover-trading/gold-v2-mark-execution/episodes.sqlite?mode=ro"
        with closing(sqlite3.connect(uri,uri=True,timeout=.2)) as db:
            rows=db.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchall()
            if rows!=[(scope.account_id,)]:
                return None
        doc=optional(EXPORT/"intelligence.json")
        h=doc["strategy_performance"]
        if (h["policy_version"]!="gold-v22-policy.1" or doc["execution_effect"]!="none"
                or doc["runtime"]["symbol"]!="XAUTUSD" or not isinstance(h["trades"],list)):
            return None
        return dict(policy_version=h["policy_version"],policy_revision=h["policy_revision"],
                    source="legacy_gold_intelligence",basis="net_before_funding",
                    trades=[pick(t,"strategy opened closed direction quantity entry_price gross_pnl fees net_before_funding pnl_check")
                            for t in h["trades"] if isinstance(t,dict)])
    except (sqlite3.Error,ValueError,KeyError,TypeError):
        return None


def capture():
    if ROOT.resolve() != ROOT or hashlib.sha256((ROOT/"gold-v23-runtime-manifest.json").read_bytes()).hexdigest() != MANIFEST:
        raise ValueError("wrong release")
    sys.path.insert(0, str(ROOT))
    from research.gold_v23.operational_entry import CONFIG_PATH, config_value, DATA_ROOT
    from research.gold_v23.operational_projection import ReadOnlyJournal, report
    from research.gold_v23.strategy_control import Registry
    raw = CONFIG_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "8af0b7766e188128553668b85ee1605fda238b4a7a8440e4b901ba96855dc309":
        raise ValueError("configuration changed")
    scope, model = config_value(json.loads(raw))
    journal = ReadOnlyJournal(DATA_ROOT/"v23-execution-operational.sqlite", scope)
    policy = Registry(DATA_ROOT/"settings.sqlite", account=scope.account_id,
                      environment=scope.environment, symbol=scope.symbol)
    modes = policy.snapshot()
    now = int(time.time())
    view = report(journal, start=1796063400, end=now+1, as_of=now)
    if modes != policy.snapshot():
        raise ValueError("policy changed during observation")
    r = view.pop("runtime") or {}
    view["runtime"] = pick(r, "observed_at engine_version status execution_enabled account_lease_held lifecycle policy_revision release_identity")
    for key, fields in {
        "account": "observed_at signed_contracts orders_complete position_complete leverage equity_usd available_margin_usd unrealized_gross_usd",
        "market": "observed_at boundary bars tape_bars source",
        "quote": "observed_at bid ask mark",
        "management": "status action reason",
        "lifecycle_analytics": "cycles cycle_seconds",
        "learning": "recorded",
    }.items():
        view["runtime"][key] = pick(r.get(key) or {}, fields)
    view["runtime"]["decisions"] = [pick(e,"family status reason mode candidates") for e in r.get("family_evaluations",[])]
    view["runtime"]["warnings"] = [w["code"] for w in r.get("warnings",[]) if type(w)==dict and "code" in w]
    wallet = optional(EXPORT/"wallet.json")
    balances = {}
    if (wallet.get("execution_effect")=="none" and wallet.get("start_us")==1796063400000000
            and type(wallet.get("markets")) == dict):
        w = wallet["markets"].get("XAUTUSD")
        if (type(w)==dict and w.get("account_identity_matches_engine") is True
                and w.get("status")=="signed_wallet_and_postings_observed"):
            balances = pick(w,"status observed_at account_identity_matches_engine equity_usd wallet_balance_usd available_balance_usd posting_count posting_totals_usd posting_counts end_us")
            balances["generated"] = wallet.get("generated")
            balances["transactions"]=[pick(t,"at type amount asset") for t in (w.get("transactions") or [])[-2000:] if type(t)==dict] if isinstance(w.get("transactions"),list) else None
            balances["net_posted_trading_cashflow_usd"]=w.get("net_posted_trading_cashflow_usd")
    learning,shadow=ancillary(scope,DATA_ROOT)
    from .evidence_view import read_evidence
    fingerprint=hashlib.sha256(("report-v1/"+scope.account_id).encode()).hexdigest()
    return dict(as_of=now, policy=modes, wallet=balances, projection=view,learning=learning,shadow=shadow,archive=legacy(scope),
                evidence=read_evidence(fingerprint,now,r.get("evidence_health"),journal=journal,unit=model.contract_units),
                symbol=scope.symbol, environment=scope.environment,
                account_scope=hashlib.sha256(("report-v1/"+scope.account_id).encode()).hexdigest())


if __name__ == "__main__":
    print(json.dumps(capture(), allow_nan=False, separators=(",",":")))
