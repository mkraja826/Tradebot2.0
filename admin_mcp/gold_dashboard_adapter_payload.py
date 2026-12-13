"""Embedded reader overlay for the existing Gold dashboard release.

The console provisioner pins the deployed reader's original SHA-256 before
publication. No broker or execution access; wallet/history sources stay intact.
"""
import json
import math
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from .gold_reporting_snapshot import read_session

START = 1796063400
SYMBOLS = {"GOLD": "XAUTUSD"}

def _number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError, OverflowError):
        return None

def _read(directory, name, now, max_age, start_key, start):
    try:
        path = Path(directory) / name
        with path.open("rb") as stream:
            raw = stream.read(8_000_001)
        if len(raw) > 8_000_000:
            return None
        data = json.loads(raw)
        generated = _number(data.get("generated"))
        if (data.get(start_key) != start or data.get("execution_effect") != "none"
                or generated is None or not -30 <= now - generated <= max_age):
            return None
        return data
    except (OSError, ValueError, TypeError, AttributeError):
        return None

def _timestamp(value):
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.timestamp() if dt.tzinfo is not None else None
        except (ValueError, OverflowError):
            return None
    return _number(value)

def _observed_episodes(row, now, *, start=START):
    performance = row.get("performance")
    if not isinstance(performance, dict):
        return None
    history_at = _number(row.get("history_observed_at"))
    if history_at is None or not -30 <= now - history_at <= 420:
        return None
    episodes = performance.get("episodes")
    if not isinstance(episodes, list):
        return None
    output = []
    identities = {}
    duplicates = conflicts = 0
    for item in episodes:
        if not isinstance(item, dict) or item.get("carry_in") is not False:
            continue
        opened, closed = _timestamp(item.get("opened")), _timestamp(item.get("closed"))
        if opened is None or closed is None or not start <= opened <= closed <= now + 30:
            continue
        direction = str(item.get("direction", "")).upper()
        if direction not in ("LONG", "SHORT"):
            continue
        gross, fees, net = (_number(item.get(k)) for k in ('gross_pnl', 'fees', 'net_before_funding'))
        check = 'cost_details_unavailable'
        if gross is not None and fees is not None and net is not None:
            try:
                with localcontext() as context:
                    context.prec = 60
                    difference = abs(Decimal(str(item['gross_pnl']))-Decimal(str(item['fees']))-Decimal(str(item['net_before_funding'])))
                    check = 'gross_minus_fees_matches' if difference <= Decimal('0.00000001') else 'inconsistent'
            except InvalidOperation:
                check = 'inconsistent'
        episode = {"opened": opened, "closed": closed, "direction": direction,
                       "quantity": _number(item.get("quantity")),
                       "entry_price": _number(item.get("entry_price")),
                       "gross_pnl": gross, "fees": fees,
                       "net_before_funding": None if check == 'inconsistent' else net,
                       "pnl_check": check}
        key = (opened, closed, direction, episode['quantity'], episode['entry_price'])
        if key in identities:
            duplicates += 1
            previous = output[identities[key]]
            if previous != episode:
                conflicts += 1
                previous.update(net_before_funding=None, gross_pnl=None, fees=None, pnl_check='conflicting_duplicate')
            continue
        identities[key] = len(output)
        output.append(episode)
    return {"basis": "observed_open_time_episodes_not_official_fire_cohorts",
            "history_complete_reported": row.get("history_complete") is True,
            "funding_reconciled": False, "wallet_reconciled": False,
            "observed_at": history_at, "duplicates_excluded": duplicates,
            "conflicting_records": conflicts, "episodes": output}

def read_dashboard_exports(directory, *, now=None):
    """Return observed snapshots, not signed trade reconciliation."""
    now = time.time() if now is None else now
    current = _read(directory, "current.json", now, 110, "start", START)
    wallet = _read(directory, "wallet.json", now, 420, "start_us", START * 1_000_000)
    rows = current.get("markets") if current else None
    wallets = wallet.get("markets") if wallet else None
    session=read_session(now=now)
    session_ready=(session.get('status')=='observed'
        and session.get('numbering_complete') is True and session.get('historical_unresolved_count')==0)
    cutoff=session.get('start_utc')
    accounts = {}
    for account, symbol in SYMBOLS.items():
        result = {"symbol": symbol, "status": "unavailable", "wallet": None,
                  "execution": None, "observed_history": None, "complete_strategy_pnl": None}
        accounts[account] = result
        matches = [r for r in rows if isinstance(r, dict) and r.get("symbol") == symbol] if isinstance(rows, list) else []
        row = matches[0] if len(matches) == 1 else None
        if row is not None:
            result['observed_history'] = _observed_episodes(row, now, start=cutoff) if session_ready else None
            if result['observed_history'] is not None:
                result['status'] = 'history_observed'
        w = wallets.get(symbol) if isinstance(wallets, dict) else None
        if isinstance(w, dict) and w.get("account_identity_matches_engine") is True and w.get("status") == "signed_wallet_and_postings_observed":
            result["wallet"] = {k: _number(w.get(k)) for k in (
                "equity_usd", "wallet_balance_usd", "available_balance_usd",
                "net_posted_trading_cashflow_usd")}
            result["wallet"]["transactions"] = [{"at":_number(x.get("at")),"type":str(x.get("type",""))[:80],"asset":str(x.get("asset",""))[:20],"amount":_number(x.get("amount"))} for x in w["transactions"] if isinstance(x,dict) and _number(x.get("at")) is not None and _number(x.get("amount")) is not None] if isinstance(w.get("transactions"),list) else None
            result["wallet"]["basis"] = "account_postings_not_strategy_pnl"
            result["wallet"]["opening_equity_verified"] = w.get("opening_equity_verified") is True
            result["wallet"]["observed_at"] = _timestamp(w.get("observed_at"))
            totals = w.get("posting_totals_usd") or {}
            result["wallet"]["funding_postings_usd"] = _number(totals.get("funding"))
            result["wallet"]["commission_postings_usd"] = _number(totals.get("commission"))
            result["status"] = "wallet_observed"
        if row is None:
            continue
        observed = _number(row.get("observed_at"))
        if row.get("available") is not True or observed is None or not -30 <= now - observed <= 110:
            continue
        result["execution"] = {
            "status": row.get("status"), "protection_reported": row.get("protection"),
            "position_count": _number(row.get("position_count")),
            "open_order_count": _number(row.get("open_order_count")),
            "history_complete_reported": row.get("history_complete") is True,
            "observed_at": observed,
            "positions": [{k: _number(p.get(k)) for k in
                           ("quantity", "entry_price", "mark_price", "unrealized_pnl")}
                          for p in (row.get("positions") or []) if isinstance(p, dict)],
            "protective_orders": [{**{k: _number(p.get(k)) for k in ("trigger",)},
                                   **{k: p.get(k) if isinstance(p.get(k), bool) else None
                                      for k in ("matching_quantity", "reduce_only", "valid_trigger")},
                                   "side": p.get("side") if p.get("side") in ("buy", "sell") else None,
                                   "type": p.get("type") if p.get("type") in ("stop_loss_order", "take_profit_order", "stop_loss", "take_profit") else None}
                                  for p in (row.get("legs") or []) if isinstance(p, dict)],
        }
        result["status"] = "wallet_and_execution_observed" if result['wallet'] is not None else 'execution_observed'
    return {"mode": "read_only", "source": "existing_dashboard_exports", "reporting_session":session,
            "is_mock": False, "start": START, "accounts": accounts,
            "checked_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "current_generated_at": current.get("generated") if current else None,
            "wallet_generated_at": wallet.get("generated") if wallet else None,
            "official_inception": "2026-11-30T18:30:00+00:00",
            "performance_basis": "observed_open_time_episodes_not_official_fire_cohorts",
            "complete_strategy_pnl": None,
            "stale": current is None or wallet is None}


def read_current_execution_exports(directory, *, now=None):
    """Existing analytics connector contract, using only sanitized history.

    Historical evidence is independently dated; unavailable live execution
    telemetry must not erase still-fresh observed history or imply flatness.
    """
    now = time.time() if now is None else now
    current = _read(directory, "current.json", now, 90, "start", START)
    session=read_session(now=now)
    session_ready=(session.get('status')=='observed'
        and session.get('numbering_complete') is True and session.get('historical_unresolved_count')==0)
    cutoff=session.get('start_utc')
    markets = []
    rows = current.get("markets") if current else None
    for account, symbol in SYMBOLS.items():
        matches = [r for r in rows if isinstance(r, dict) and r.get("symbol") == symbol] if isinstance(rows, list) else []
        row = matches[0] if len(matches) == 1 else {}
        history = _observed_episodes(row, now, start=cutoff) if session_ready else None
        markets.append({
            "symbol": symbol,
            "engine": "Gold V2",
            "available": history is not None,
            "status": "observed_history_only" if history is not None else "history_unavailable_or_stale",
            "history_complete": history["history_complete_reported"] if history else False,
            "performance": {"basis": "Observed episodes in the protected reporting window; not reconciled strategy P&L.",
                            "episodes": history["episodes"]} if history else None,
        })
    return {"start": START, "generated": current.get("generated") if current else None, "reporting_session":session,
            "stale": current is None, "markets": markets,
            "execution_effect": "none"}
