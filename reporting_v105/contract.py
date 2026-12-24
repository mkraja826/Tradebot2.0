"""One bounded observation. No network, orders, policy writes or runtime imports."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from math import isfinite
import json
import re
import time
from .capture import COMMIT, MANIFEST

SCHEMA = "recover.gold.reporting.2"
START = 1796063400
FAMILIES = ("mark_trend_pullback", "mark_swing_continuation", "mark_structure_breakout",
            "mark_volatility_expansion", "mark_vwap_mean_reversion", "mark_opening_range_breakout")
SCOPE = dict(symbol="XAUTUSD", environment="delta_india_demo", execution_effect="none")
PAGES = ("overview","terminal","strategies","intelligence","analytics","wallet","control")


def check(condition):
    if not condition:
        raise ValueError("unverified reporting input")


def number(x):
    return type(x) in (float, int) and isfinite(x)


def iso(t):
    return datetime.fromtimestamp(t,timezone.utc).isoformat().replace("+00:00","Z") if number(t) else None


def fresh(t, now, ttl=60):
    return number(t) and 0 <= now-t <= ttl


def encode(value):
    return json.dumps(value,allow_nan=False,sort_keys=True,separators=(",",":")).encode()


def total(rows, key):
    if not rows or any(not number(t.get(key)) for t in rows):
        return None
    return float(sum(Decimal(str(t[key])) for t in rows))


def summarize(rows):
    return dict(closed=len(rows), net_usd=total(rows,"net_usd"), gross_usd=total(rows,"gross_usd"),
                fees_usd=total(rows,"fees_usd"), funding_usd=total(rows,"funding_usd"),
                wins=sum(t["net_usd"]>0 for t in rows),
                latest_exit=iso(max((t["closed_at"] for t in rows),default=None)))


def verified_history(d, now):
    # One row per closed position from the execution journal. Never count wallet
    # postings or fills as additional exits. Identical prints may be legitimate.
    rows, warnings = [], []
    for t in d["trades"]:
        try:
            check(t.get("accounting")=="verified_as_observed" and t["family"] in FAMILIES)
            check(number(t["closed_at"]) and START<=t["closed_at"]<=now)
            check(all(number(t[k]) for k in ("gross_usd","fees_usd","funding_usd","net_usd")))
            check(t["fees_usd"]>=0 and abs(t["gross_usd"]-t["fees_usd"]-t["funding_usd"]-t["net_usd"])<1e-7)
            rows.append(dict(t,closed_utc=iso(t["closed_at"]),entry_utc=iso(t.get("entry_at"))))
        except (KeyError,ValueError,TypeError,AttributeError):
            warnings.append("unverified_closed_trade")
    return sorted(rows,key=lambda t:t["closed_at"]),warnings


def order_summary(r,a,qty,pos):
    # Snapshot.flat() rejects a pending entry and other orders. owned_open
    # adds protective_orders_unverified for any missing or mismatched leg.
    unknown=dict(count=None,legs=None,status="unverified")
    if a.get("orders_complete") is not True or qty is None:
        return unknown
    if qty==0 and r.get("lifecycle")=="flat_observed":
        return dict(count=0,legs=[],status="observed_flat",observed_at=a["observed_at"])
    if (pos and r.get("lifecycle")=="owned_open" and r.get("status")=="holding"
        and pos.get("terminal_entry") is True and pos.get("pending_command") is False
        and "protective_orders_unverified" not in r.get("warnings",[])
        and all(number(pos.get(k)) and pos[k]>0 for k in ("stop","target"))):
        legs=[dict(trigger=pos[k],type=t,reduce_only=True,matching_quantity=True,
                   valid_trigger=True,side="sell" if qty>0 else "buy")
              for k,t in (("stop","stop_loss"),("target","take_profit"))]
        return dict(count=2,legs=legs,status="matching_bracket_at_observation",observed_at=a["observed_at"])
    return unknown


def build(src):
    now = src["as_of"]
    check(type(now)==int and now>=START and all(src.get(k)==SCOPE[k] for k in ("symbol","environment")))
    check(re.fullmatch("[a-f0-9]{64}",src["account_scope"]))
    d,p = src["projection"],src["policy"]
    check(d["execution_effect"]=="none" and d["version"]=="gold-v23-operational-projection.1")
    check(p["symbol"]=="XAUTUSD" and p["environment"]==SCOPE["environment"] and p["version"]=="gold-v23-control.1")
    check(type(p["revision"])==int and p["revision"]>=0 and set(p["settings"])==set(FAMILIES))
    modes = {k:v["mode"] for k,v in p["settings"].items()}
    check(all(m in ("disabled","enabled","shadow") for m in modes.values()))
    trades,warnings = verified_history(d,now)
    warnings += [w["code"] for w in d["warnings"]]
    r = d.get("runtime") or {}
    ident = r.get("release_identity") or {}
    bound = (ident.get("source_commit")==COMMIT and ident.get("manifest_sha256")==MANIFEST
             and ident.get("loaded_source_verified") is True and r.get("engine_version")=="Gold V1.0.6")
    current = bound and fresh(r.get("observed_at"),now) and d["runtime_connected"] is True
    if not current:
        warnings.append("runtime_stale_or_unverified")
        r = {}
    if r.get("policy_revision") not in (None,p["revision"]):
        warnings.append("observed_policy_revision_differs")
    a = r.get("account") or {}
    qty = a.get("signed_contracts")
    if not (fresh(a.get("observed_at"),now) and a.get("position_complete") is True and number(qty)):
        qty = None
    state = "unknown" if qty is None else "flat" if qty==0 else "long" if qty>0 else "short"
    pos = d.get("position")
    if pos and (qty is None or not qty or pos["family"] not in FAMILIES or pos["side"]*pos["contracts"]!=qty):
        warnings.append("position_ownership_unverified")
        pos = None
    market = r.get("market") or {}
    decisions = r.get("decisions",[])
    scan = (fresh(market.get("observed_at"),now) and len(decisions)==6
            and {e.get("family") for e in decisions}==set(FAMILIES))
    wallet = src.get("wallet") or {}
    if not (fresh(wallet.get("generated"),now,660) and wallet.get("account_identity_matches_engine") is True
            and wallet.get("status")=="signed_wallet_and_postings_observed"):
        wallet = None
        warnings.append("wallet_unverified_or_stale")
    if d["accounting_pending"] or d["undated_unattributed"]:
        warnings.append("accounting_incomplete")
    archive=src.get("archive")
    if archive:
        good=[]
        for t in archive.get("trades",[]):
            try:
                check(t["pnl_check"]=="gross_minus_fees_matches" and number(t["closed"]) and START<=t["closed"]<=now)
                check(isinstance(t["strategy"],str) and t["strategy"])
                gross,fee,net=(Decimal(str(t[k])) for k in ("gross_pnl","fees","net_before_funding"))
                check(all(v.is_finite() for v in (gross,fee,net)) and fee>=0 and abs(gross-fee-net)<Decimal("0.0000001"))
                good.append(t)
            except (KeyError,ValueError,TypeError,ArithmeticError):
                warnings.append("legacy_attribution_unverified")
        archive=dict(archive,trades=good)
    snapshot = dict(**SCOPE, schema=SCHEMA, as_of=now, as_of_utc=iso(now), account_scope=src["account_scope"],
        release=dict(commit=COMMIT,manifest=MANIFEST,verified=current,version=r.get("engine_version")),
        runtime_fresh=current, observed_at=r.get("observed_at"), observed_utc=iso(r.get("observed_at")),
        execution_enabled=r.get("execution_enabled"), lease=r.get("account_lease_held"),
        controller=r.get("status"), cycles=r.get("lifecycle_analytics",{}).get("cycles"),
        market=market, quote=r.get("quote"), scanner_fresh=scan, decisions=decisions if scan else [],
        scan_utc=iso(market.get("observed_at")) if scan else None,
        policy_revision=p["revision"], modes=modes, position_state=state, signed_contracts=qty,
        account=a if qty is not None else {}, position=pos, management=r.get("management"),
        orders=order_summary(r,a,qty,pos), wallet=wallet, movements=d.get("movements",[]),
        start=START, trades=trades, performance=summarize(trades),
        strategies={k:summarize([t for t in trades if t["family"]==k]) for k in FAMILIES},
        pending=d["accounting_pending"], undated=d["undated_unattributed"],
        archive=archive,shadow=src.get("shadow"), learning=src.get("learning"), warnings=warnings+r.get("warnings",[]))
    snapshot["evidence"]=(src.get("evidence") if current else None) or dict(
        status="unavailable",observed_at=None,published_at=now,age_seconds=None,
        reason="no_evidence" if current else "unverified_runtime")
    snapshot["snapshot_id"]=sha256(encode(snapshot)).hexdigest()
    return snapshot


def validate(doc,now=None):
    now = time.time() if now is None else now
    check(doc["schema"]==SCHEMA and all(doc.get(k)==v for k,v in SCOPE.items()))
    check(doc["release"]["commit"]==COMMIT and doc["release"]["manifest"]==MANIFEST)
    check(fresh(doc["as_of"],now) and (not doc["runtime_fresh"] or fresh(doc["observed_at"],now)))
    check(doc["snapshot_id"]==sha256(encode({k:v for k,v in doc.items() if k!="snapshot_id"})).hexdigest())
    check(doc["performance"]==summarize(doc["trades"]) and set(doc["modes"])==set(FAMILIES))
    return doc
