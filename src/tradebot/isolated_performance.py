"""Signed, read-only, independently scoped BTC and Gold performance evidence.

Financial views have two disjoint meanings:
1. Wallet posted trading cash flows: complete broker-signed account-wide windows;
   not necessarily autonomous FIRE attributable or full realized trade P&L.
2. Closed FIRE trade P&L: ONLY when all owned broker orders, fills and wallet
   postings satisfy the existing strict fire_reconciliation.analyse contract.
Unknown funding, pagination, fills or order identities never become a $0 gain.
No orders, no AI calls, no DB writes, no cross-subaccount aggregation.
"""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from threading import Lock, Thread
import json
import os
import sqlite3
import time

from tradebot.delta import DEMO_API
from tradebot.fire_reconciliation import (
    ReconciliationError, analyse, identifier, normalize_fill, normalize_posting,
    number, timestamp_us, unique)
from tradebot.isolated_dashboard import ACCOUNTS, _sqlite, _read_keyfile, _user_id
from tradebot.signed_margin_mode import _parent_signed_subaccount_mode

# Official reporting inception: 1 December 2026, 00:00 Asia/Kolkata.
OFFICIAL_INCEPTION_US = 1796063400 * 1_000_000
WINDOW_DAYS = 7
WINDOW_US = WINDOW_DAYS * 86400 * 1_000_000
MAX_RECEIPTS = 144
POSTED_TYPES = frozenset(("cashflow", "settlement", "funding",
    "commission", "commission_rebate", "liquidation_fee"))
EXTERNAL_TYPES = frozenset(("deposit", "withdrawal", "withdrawal_cancellation",
    "external_deposit", "sub_account_transfer", "conversion", "fund_deposit",
    "fund_withdrawal", "fund_wallet_deposit", "fund_wallet_withdrawal"))
FEE_TYPES = frozenset(("commission", "commission_rebate", "liquidation_fee"))
CLOSED = frozenset(("flat_verified", "aborted_flat", "cancelled_flat_verified"))
PENDING = frozenset(("protected_active", "reasoning", "submitting",
    "reconciling", "verifying_protection", "exposure_unknown", "created"))


def _utc(us):
    return datetime.fromtimestamp(us / 1_000_000, timezone.utc).isoformat()


def _amount(v):
    return format(v, "f")


def _read_trades(root, *, start_us, cutoff_us):
    """A bounded immutable snapshot; never initialize or alter FIRE ledgers."""
    name = "fire-ops.sqlite" if root.name == "btc-isolated" else "fire-xaut.sqlite"
    with closing(_sqlite(root / name)) as db:
        rows = db.execute(
            "SELECT press,created_at,status,result FROM fire_requests "
            "ORDER BY created_at DESC LIMIT ?", (MAX_RECEIPTS+1,)).fetchall()
    overflow = len(rows) > MAX_RECEIPTS
    if overflow:
        rows = rows[:MAX_RECEIPTS]
    out=[]
    for press, created, status, raw in rows:
        try:
            stamp=timestamp_us(created)
            if stamp < start_us:
                continue
            if not start_us <= stamp <= cutoff_us:
                raise ValueError("Receipt timestamp outside current broker window")
            payload=json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("Invalid receipt")
            if not isinstance(press, str) or len(press)!=32 or not all(
                    x in "0123456789abcdef" for x in press):
                raise ValueError("Invalid FIRE ownership")
            out.append({"id":press, "created_at":created,
                        "at_us":stamp, "status":str(status), "body":payload})
        except (ReconciliationError, ValueError, TypeError):
            raise ValueError("Malformed local FIRE receipt") from None
    return out, overflow


def _cashflows(postings, *, start_us, end_us):
    """Posted wallet movements in USD, with external transfers excluded.

    Signed wallet history is account-wide. This is NEVER a sum attributed to
    the AI strategy, nor a replacement for complete fill-level reconciliation.
    """
    partitions={}
    for name, boundary in (("last_24h",end_us-86400*1_000_000),
                           ("last_7d",start_us)):
        values={k:Decimal(0) for k in ("gross_cashflow_usd", "fees_usd",
                                       "funding_usd")}
        included=excluded=unknown=0
        for p in postings:
            if p["at_us"] < boundary or p["at_us"] > end_us:
                continue
            if p["type"] in EXTERNAL_TYPES:
                excluded += 1
                continue
            if p["type"] not in POSTED_TYPES or p["asset"] != "USD":
                unknown += 1
                continue
            amount=number(p["amount"])
            key=("fees_usd" if p["type"] in FEE_TYPES else
                 "funding_usd" if p["type"]=="funding" else "gross_cashflow_usd")
            values[key]+=amount
            included+=1
        net=sum(values.values(),Decimal(0))
        partitions[name]={
            "status":"verified_posted_cashflow" if not unknown else
                "unclassified_postings",
            "posted_net_usd":_amount(net) if not unknown else None,
            "gross_cashflow_usd":_amount(values["gross_cashflow_usd"]) if not unknown else None,
            "fees_usd":_amount(values["fees_usd"]) if not unknown else None,
            "funding_usd":_amount(values["funding_usd"]) if not unknown else None,
            "included_postings":included, "excluded_external_transfers":excluded,
            "unclassified_postings":unknown,
            "is_strategy_attributed":False,
            "is_verified_trade_pnl":False,
        }
    return partitions


# Bounded, read-only inception reporting; never alter order/ledger state.
OFFICIAL_MAX_HISTORY_DAYS = 30


def _official_ist_day_buckets(postings, *, end_us):
    """Verified wallet cashflow by IST calendar day, from Dec 1 inclusive.

    Requires a complete broker-signed inception-to-end evidence collection.
    A half-open day boundary ensures no posting is counted twice.
    Missing/unknown posting categories withhold that day's monetary totals.
    """
    if end_us < OFFICIAL_INCEPTION_US:
        raise ValueError("Before official inception")
    step = 86400 * 1_000_000
    offset = timedelta(hours=5, minutes=30)
    out = []
    for begin in range(OFFICIAL_INCEPTION_US, end_us + 1, step):
        finish = min(begin + step, end_us + 1)
        wallet = _cashflows(postings, start_us=begin,
                            end_us=finish - 1)["last_7d"]
        ist_day = (datetime.fromtimestamp(begin / 1_000_000,
                    timezone.utc) + offset).date().isoformat()
        out.append(dict(wallet, date_ist=ist_day, start=_utc(begin),
                        end_exclusive=_utc(finish), partial=finish < begin + step,
                        is_verified_trade_pnl=False))
    return out


def _official_wallet_history(broker, recent_postings, *, recent_start_us, end_us):
    """Return complete signed wallet flow from Dec 1 or withhold the total.

    Reuse the existing complete seven-day window. After day seven, read only
    the historical gap; the broker's paginated wallet reader rejects partial
    pages. Both spans include their boundary, hence signed-ID deduplication.
    This does NOT establish strategy-attributed profit.
    """
    if end_us < OFFICIAL_INCEPTION_US:
        return None, None, "before_inception"
    if end_us - OFFICIAL_INCEPTION_US > OFFICIAL_MAX_HISTORY_DAYS * 86400 * 1_000_000:
        return None, None, "history_horizon_exceeded"
    if recent_start_us <= OFFICIAL_INCEPTION_US:
        combined = recent_postings
    else:
        try:
            old_raw = broker.wallet_postings(OFFICIAL_INCEPTION_US, recent_start_us)
            old = unique([normalize_posting(p) for p in old_raw])
            if any(not OFFICIAL_INCEPTION_US <= p["at_us"] <= recent_start_us
                   for p in old):
                raise ValueError("Historical posting outside complete window")
            combined = unique(old + recent_postings)
        except Exception:
            # An independent historical fetch must never invalidate an otherwise
            # complete seven-day report, nor create a partial inception total.
            return None, None, "history_unavailable"
    wallet = _cashflows(combined, start_us=OFFICIAL_INCEPTION_US,
                        end_us=end_us)["last_7d"]
    daily = _official_ist_day_buckets(combined, end_us=end_us)
    return wallet, daily, "complete_signed_history"


def _cashflow_buckets(postings, *, start_us, end_us):
    """Complete signed-wallet cashflow buckets, not trading profit.

    A bucket is withheld if any in-scope posting type or asset cannot be
    classified. Entries are half-open to prevent duplicate boundary events.
    """
    def summarize(begin, finish, label, *, partial=False):
        amount = {key: Decimal(0) for key in
                  ("gross_cashflow_usd", "fees_usd", "funding_usd")}
        included = unknown = excluded = 0
        for p in postings:
            if not begin <= p["at_us"] < finish:
                continue
            if p["type"] in EXTERNAL_TYPES:
                excluded += 1
                continue
            if p["asset"] != "USD" or p["type"] not in POSTED_TYPES:
                unknown += 1
                continue
            key = ("fees_usd" if p["type"] in FEE_TYPES else
                   "funding_usd" if p["type"] == "funding"
                   else "gross_cashflow_usd")
            amount[key] += number(p["amount"])
            included += 1
        total = sum(amount.values(), Decimal(0))
        return {
            "label": label, "start": _utc(begin),
            "status": "verified_posted_cashflow" if unknown == 0
                      else "unclassified_postings",
            "posted_net_usd": _amount(total) if unknown == 0 else None,
            "fees_usd": _amount(amount["fees_usd"]) if unknown == 0 else None,
            "funding_usd": _amount(amount["funding_usd"]) if unknown == 0 else None,
            "included_postings": included, "unclassified_postings": unknown,
            "excluded_external_transfers": excluded, "partial": partial,
            "is_verified_trade_pnl": False, "is_strategy_attributed": False,
        }

    # Twelve consecutive two-hour rolling buckets cover the prior 24 hours.
    step = 2 * 3600 * 1_000_000
    hourly = []
    for i in range(12):
        left = end_us - (12-i)*step
        right = min(end_us+1, left+step)
        hourly.append(summarize(left, right, _utc(left)[11:16]+" UTC",
                                partial=i == 11))
    # Seven UTC calendar days, including the current incomplete UTC day.
    now = datetime.fromtimestamp(end_us/1_000_000, timezone.utc)
    midnight = now.replace(hour=0,minute=0,second=0,microsecond=0)
    daily=[]
    for i in range(7):
        day = midnight - timedelta(days=6-i)
        left = int(day.timestamp()*1_000_000)
        right = min(end_us+1, left+86400*1_000_000)
        daily.append(summarize(left,right,day.strftime("%d %b"),
                               partial=i==6))
    return {
        "last_24h": hourly, "last_7d": daily,
        "source": "complete_signed_wallet_postings",
        "is_verified_trade_pnl": False,
        "is_strategy_attributed": False,
    }


def _trade_distribution(trades, *, truncated=False):
    """Mutually exclusive 7-day FIRE outcomes, without inventing win rates."""
    groups = {
        "verified_wins": 0, "verified_losses": 0, "verified_breakeven": 0,
        "no_order": 0, "open_or_unresolved": 0, "unverified": 0,
    }
    for row in trades:
        if row.get("is_net_realized_pnl") is True:
            amount = number(row["net_realized_pnl_usd"])
            key = ("verified_wins" if amount > 0 else
                   "verified_losses" if amount < 0 else "verified_breakeven")
        elif row.get("reconciliation_status") == "no_order":
            key = "no_order"
        elif row.get("reconciliation_status") == "position_open_or_unresolved":
            key = "open_or_unresolved"
        else:
            key = "unverified"
        groups[key] += 1
    return {
        "counts": groups, "total": len(trades),
        "coverage": "partial_bounded_receipts" if truncated else "complete_7d_receipts",
        "is_win_rate": False,
    }


def _verified_trade_cohorts(trades, *, start_us, end_us, truncated):
    """Group only broker-reconciled FIRE outcomes by request's IST day.

    The receipt timestamp is the original recorded attempt time, NOT the
    position close/realization time. Financial results here describe a
    verified cohort of requests, never account-wide realized daily P&L.
    A truncated local ledger cannot prove a complete cohort population.
    """
    if truncated:
        return {"status": "incomplete_receipt_history",
                "window_start": _utc(start_us), "as_of": _utc(end_us),
                "days": None, "is_account_net_realized_pnl": False}
    if end_us < OFFICIAL_INCEPTION_US:
        return {"status": "before_inception",
                "window_start": _utc(start_us), "as_of": _utc(end_us),
                "days": None, "is_account_net_realized_pnl": False}
    offset_us = 330 * 60 * 1_000_000
    day_us = 86400 * 1_000_000
    groups = {}
    for row in trades:
        stamp = timestamp_us(row.get("time"))
        if not start_us <= stamp <= end_us:
            raise ValueError("Reconciled receipt outside signed period")
        if stamp < OFFICIAL_INCEPTION_US:
            continue
        day_id = (stamp + offset_us) // day_us
        day = datetime.fromtimestamp(day_id * 86400, timezone.utc).date().isoformat()
        group = groups.setdefault(day, {"recorded_attempts": 0,
                                         "verified_closed_trades": 0,
                                         "verified_wins": 0,
                                         "verified_losses": 0,
                                         "unverified_or_open": 0,
                                         "no_order": 0,
                                         "_net": Decimal(0)})
        group["recorded_attempts"] += 1
        if (row.get("is_net_realized_pnl") is True and
                row.get("reconciliation_status") == "broker_reconciled" and
                row.get("net_realized_pnl_usd") is not None):
            pnl = number(row["net_realized_pnl_usd"])
            group["_net"] += pnl
            group["verified_closed_trades"] += 1
            group["verified_wins"] += pnl > 0
            group["verified_losses"] += pnl < 0
        elif row.get("reconciliation_status") == "no_order":
            group["no_order"] += 1
        else:
            group["unverified_or_open"] += 1
    days = []
    for day, values in sorted(groups.items()):
        net = values.pop("_net")
        days.append({"date_ist": day, **values,
                     "verified_subset_net_usd": (
                         _amount(net) if values["verified_closed_trades"] else None)})
    return {"status": "complete_bounded_receipt_history",
            "window_start": _utc(start_us), "as_of": _utc(end_us),
            "official_inception": _utc(OFFICIAL_INCEPTION_US),
            "date_basis": "fire_request_recorded_at_ist",
            "inception_policy": "exclude_requests_recorded_before_dec_1_ist",
            "is_account_net_realized_pnl": False,
            "is_full_strategy_profitability": False, "days": days}


# Long-period FIRE cohorts require an independent, complete read-only
# ledger scan. Both limits are explicit: too many records => no official P&L.
MAX_OFFICIAL_LEDGER_SCAN = 4096
MAX_OFFICIAL_RECEIPTS = 144


def _read_official_trades(root, *, cutoff_us):
    """Read complete local FIRE receipts since Dec 1 without modifying SQLite.

    Scan a bounded *whole ledger*, rather than a latest-N slice: earlier
    experimental attempts must not cause false truncation of official data.
    Any scan/official cap, malformed receipt or future timestamp fails closed.
    """
    name = "fire-ops.sqlite" if root.name == "btc-isolated" else "fire-xaut.sqlite"
    if root.name not in ("btc-isolated", "gold-isolated"):
        raise ValueError("Isolated FIRE ledger required")
    with closing(_sqlite(root / name)) as db:
        rows = db.execute(
            "SELECT press,created_at,status,result FROM fire_requests "
            "ORDER BY rowid DESC LIMIT ?", (MAX_OFFICIAL_LEDGER_SCAN+1,)
        ).fetchall()
    if len(rows) > MAX_OFFICIAL_LEDGER_SCAN:
        return None, "ledger_scan_limit_exceeded"
    out = []
    for press, created, status, raw in rows:
        try:
            stamp = timestamp_us(created)
            if stamp > cutoff_us:
                raise ValueError("Future FIRE receipt")
            if stamp < OFFICIAL_INCEPTION_US:
                continue
            if (not isinstance(press, str) or len(press) != 32 or
                    not all(x in "0123456789abcdef" for x in press)):
                raise ValueError("Invalid official FIRE ownership")
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("Invalid official FIRE receipt")
            out.append({"id":press, "created_at":created, "at_us":stamp,
                        "status":str(status), "body":payload})
        except (ValueError, TypeError, ReconciliationError):
            raise ValueError("Malformed official FIRE receipt") from None
        if len(out) > MAX_OFFICIAL_RECEIPTS:
            return None, "official_receipt_limit_exceeded"
    return sorted(out, key=lambda x: (x["at_us"], x["id"])), "complete_official_receipts"


def _official_trade_history(broker, root, symbol, product, recent_fills,
                            recent_postings, *, recent_start_us, end_us):
    """Extended Dec 1 FIRE cohorts, signed orders/fills/postings; no writes.

    Only reconciled FIRE requests are represented, grouped by their request
    time rather than realized settlement date. Unknown evidence never becomes
    a known P&L result. Existing rolling 7-day reporting is independent.
    """
    if end_us < OFFICIAL_INCEPTION_US:
        return None, "before_inception"
    if end_us - OFFICIAL_INCEPTION_US > OFFICIAL_MAX_HISTORY_DAYS * 86400 * 1_000_000:
        return None, "history_horizon_exceeded"
    try:
        rows, status = _read_official_trades(root, cutoff_us=end_us)
        if rows is None:
            return None, status
        if not rows:
            return _verified_trade_cohorts(
                [], start_us=OFFICIAL_INCEPTION_US,
                end_us=end_us, truncated=False), "complete_official_receipts"
        if recent_start_us > OFFICIAL_INCEPTION_US:
            prior_fills = unique([normalize_fill(f) for f in
                broker.product_fills(product["id"],
                    start_time_us=OFFICIAL_INCEPTION_US,
                    end_time_us=recent_start_us)])
            prior_postings = unique([normalize_posting(p) for p in
                broker.wallet_postings(OFFICIAL_INCEPTION_US, recent_start_us)])
            if any(not OFFICIAL_INCEPTION_US <= x["at_us"] <= recent_start_us
                   for x in prior_fills+prior_postings):
                raise ValueError("Historical broker evidence outside gap")
        else:
            prior_fills, prior_postings = [], []
        fills = unique(prior_fills + [
            x for x in recent_fills if x["at_us"] >= OFFICIAL_INCEPTION_US])
        postings = unique(prior_postings + [
            x for x in recent_postings if x["at_us"] >= OFFICIAL_INCEPTION_US])
        if any(not OFFICIAL_INCEPTION_US <= x["at_us"] <= end_us
               for x in fills+postings):
            raise ValueError("Official broker evidence outside signed window")
        outcomes, claimed, conflicted = [], {}, set()
        for row in rows:
            item, owned = _trade_result(
                symbol, row, product, broker, fills, postings,
                OFFICIAL_INCEPTION_US, end_us)
            if owned:
                for kind, ids in (("fill",owned[0]),("posting",owned[1])):
                    for eid in ids:
                        key = (kind, eid)
                        if key in claimed:
                            conflicted.update((claimed[key], row["id"]))
                        else:
                            claimed[key] = row["id"]
            outcomes.append((row["id"],item))
        trades = [
            dict(item,net_realized_pnl_usd=None,gross_realized_pnl_usd=None,
                 fees_usd=None,funding_usd=None,is_net_realized_pnl=False,
                 reconciliation_status="unverified",
                 reason="broker_evidence_shared_between_trades")
            if rid in conflicted else item for rid, item in outcomes
        ]
        return _verified_trade_cohorts(
            trades, start_us=OFFICIAL_INCEPTION_US, end_us=end_us,
            truncated=False), "complete_signed_official_trade_cohorts"
    except Exception:
        # Never advertise full-period profitability after a partial broker GET,
        # malformed local ledger, normalization error or shared IDs.
        return None, "official_trade_evidence_unavailable"


def _overlap_evidence_summary(trade, product, fills, postings):
    """Bounded reference counts only; never expose IDs, amounts or infer P&L."""
    empty = {"status": "unavailable"}
    try:
        owned = {identifier(trade["broker_order_id"])} | {
            identifier(x) for x in (trade.get("exit_order_ids") or {}).values()}
        selected = [f for f in fills if f["order_id"] in owned]
        if len(selected) < 2:
            return empty
        first, last = selected[0]["at_us"], selected[-1]["at_us"]
        owned_fills = {f["id"] for f in selected}
        other_orders = {f["order_id"] for f in fills if f["order_id"] not in owned}
        other_fills = {f["id"] for f in fills if f["order_id"] not in owned}
        pid = identifier(product["id"])
        overlap = [p for p in postings if p["product_id"] == pid
                   and first <= p["at_us"] <= last
                   and p["type"] not in EXTERNAL_TYPES
                   and p["order_id"] not in owned
                   and p["fill_id"] not in owned_fills]
        explicit = [p for p in overlap if p["order_id"] is not None
                    or p["fill_id"] is not None]
        return {
            "status": "reference_counts_only",
            "overlapping_same_product_postings": len(overlap),
            "explicitly_referenced_unattributed": len(explicit),
            "unreferenced": len(overlap)-len(explicit),
            "present_order_references": sum(
                p["order_id"] is not None for p in explicit),
            "present_fill_references": sum(
                p["fill_id"] is not None for p in explicit),
            "known_foreign_order_references": sum(
                p["order_id"] in other_orders for p in explicit),
            "known_foreign_fill_references": sum(
                p["fill_id"] in other_fills for p in explicit),
            "unmatched_order_references": sum(
                p["order_id"] is not None and p["order_id"] not in other_orders
                for p in explicit),
            "unmatched_fill_references": sum(
                p["fill_id"] is not None and p["fill_id"] not in other_fills
                for p in explicit),
            "commission_postings": sum(p["type"] == "commission" for p in overlap),
            "cashflow_postings": sum(p["type"] == "cashflow" for p in overlap),
            "funding_postings": sum(p["type"] == "funding" for p in overlap),
            "is_verified_trade_pnl": False,
        }
    except (KeyError, TypeError, ValueError, ReconciliationError):
        return empty


def _unattributed_evidence_summary(trade, product, fills, postings):
    """Read-only posting timing/identity counts; never infer trade P&L."""
    try:
        owned = {identifier(trade["broker_order_id"])} | {
            identifier(x) for x in (trade.get("exit_order_ids") or {}).values()}
        selected = [f for f in fills if f["order_id"] in owned]
        if len(selected) < 2:
            return {"status": "unavailable"}
        first, last = selected[0]["at_us"], selected[-1]["at_us"]
        owned_fills = {f["id"] for f in selected}
        pid = identifier(product["id"])
        unrelated = [p for p in postings
                     if p["at_us"] >= first and p["type"] not in EXTERNAL_TYPES
                     and p["product_id"] in (None, pid)
                     and p["order_id"] not in owned
                     and p["fill_id"] not in owned_fills]
        after = [p for p in unrelated if p["at_us"] > last]
        return {
            "status": "timing_counts_only",
            "nonowned_since_entry": len(unrelated),
            "nonowned_during_position": len(unrelated)-len(after),
            "nonowned_after_flat_fill": len(after),
            "after_flat_without_order_or_fill_ref": sum(
                p["order_id"] is None and p["fill_id"] is None for p in after),
            "after_flat_commissions": sum(p["type"]=="commission" for p in after),
            "after_flat_cashflows": sum(p["type"]=="cashflow" for p in after),
            "after_flat_funding": sum(p["type"]=="funding" for p in after),
            "after_flat_other_types": sum(p["type"] not in (
                "commission","cashflow","funding") for p in after),
            "after_flat_unscoped_product": sum(
                p["product_id"] is None for p in after),
            "is_verified_trade_pnl": False,
        }
    except (KeyError, TypeError, ValueError, ReconciliationError):
        return {"status": "unavailable"}


def _trade_result(symbol, row, product, broker, fills, postings, start, end):
    trade=row["body"]
    base={
        "time":row["created_at"], "symbol":symbol,
        "model":str(trade.get("model") or "")[:55],
        "status":row["status"][:45],
        "direction":trade.get("direction") if trade.get("direction") in ("LONG","SHORT") else None,
        "contracts":trade.get("contracts") if type(trade.get("contracts")) is int else None,
        "leverage":trade.get("selected_leverage") if type(trade.get("selected_leverage")) is int else None,
        "net_realized_pnl_usd":None, "gross_realized_pnl_usd":None,
        "fees_usd":None, "funding_usd":None,
        "is_net_realized_pnl":False, "reconciliation_status":"unverified",
        "reason":"pending_complete_broker_evidence",
    }
    if row["status"] == "rejected_no_order" and trade.get("orders_submitted") is False:
        return dict(base,reconciliation_status="no_order",
                    reason="broker_order_not_submitted"),None
    if row["status"] not in CLOSED:
        return dict(base,reconciliation_status="position_open_or_unresolved",
                    reason="broker_finality_not_established"),None
    owned=dict(trade, id=row["id"], created_at=row["created_at"], status=row["status"])
    try:
        entry=identifier(trade.get("broker_order_id"))
        children={identifier(x) for x in (trade.get("exit_order_ids") or {}).values()}
        if not children or entry in children or len(children)!=2:
            raise ReconciliationError("entry_or_protective_orders_missing")
        orders={}
        for oid in sorted({entry}|children):
            orders[oid]=broker._request("GET","/v2/orders/"+oid,auth=True)["result"]
        result=analyse(symbol,owned,product,orders,fills,postings,start,end)
        if result.get("is_net_realized_pnl") is not True:
            return dict(base,reason="net_broker_evidence_incomplete"),None
        selected=(
            result["matched_fill_ids"],result["matched_posting_ids"])
        return dict(base,net_realized_pnl_usd=result["net_realized_pnl_usd"],
            gross_realized_pnl_usd=result["gross_realized_pnl_usd"],
            fees_usd=result["reconciled_fees_usd"],
            funding_usd=result["funding_cashflow_usd"],
            is_net_realized_pnl=True,
            reconciliation_status="broker_reconciled",
            reason="matched_order_fill_and_wallet_postings"),selected
    except ReconciliationError as exc:
        reason = str(exc)[:75]
        if reason == "overlapping_external_postings":
            return dict(base,reason=reason,
                        overlap_evidence=_overlap_evidence_summary(
                            trade, product, fills, postings)),None
        if reason == "unattributed_wallet_posting":
            return dict(base,reason=reason,
                        wallet_timing_evidence=_unattributed_evidence_summary(
                            trade, product, fills, postings)),None
        return dict(base,reason=reason),None
    except Exception:
        return dict(base,reason="broker_order_evidence_unavailable"),None


def _signed_fill_uuid_alias_probe(raw_fills, raw_postings):
    """Detect explicit broker fill UUID aliases; never expose identities."""
    from uuid import UUID

    def uuid_text(value):
        if type(value) is not str or len(value) not in (32, 36):
            return None
        try:
            return str(UUID(value))
        except (ValueError, AttributeError):
            return None

    names = ("uuid", "fill_uuid", "trade_uuid", "fill_id")
    by_name = {name: set() for name in names}
    fill_uuid_ids = set()
    rows_with_alias = 0
    for raw in raw_fills:
        if not isinstance(raw, dict):
            continue
        if (candidate := uuid_text(raw.get("id"))) is not None:
            fill_uuid_ids.add(candidate)
        sources = (raw, raw.get("meta_data") or {})
        found = False
        for source in sources:
            if not isinstance(source, dict):
                continue
            for name in names:
                if (candidate := uuid_text(source.get(name))) is not None:
                    by_name[name].add(candidate)
                    found = True
        rows_with_alias += bool(found)

    wallet_aliases = set()
    for raw in raw_postings:
        if not isinstance(raw, dict) or raw.get("transaction_type") != "commission":
            continue
        for source in (raw, raw.get("meta_data") or {}):
            if isinstance(source, dict):
                if (candidate := uuid_text(source.get("fill_uuid"))) is not None:
                    wallet_aliases.add(candidate)
    all_signed = fill_uuid_ids | set().union(*by_name.values())
    return {"status": "identity_counts_only",
            "signed_fill_count": len(raw_fills),
            "signed_fill_id_is_uuid": len(fill_uuid_ids),
            "signed_fill_rows_with_explicit_alias": rows_with_alias,
            "signed_fill_alias_key_counts": {
                k: len(v) for k, v in by_name.items()},
            "wallet_commission_uuid_references": len(wallet_aliases),
            "uuid_identity_intersection": len(wallet_aliases & all_signed),
            "is_verified_trade_pnl": False}


def collect_account_performance(broker, root, symbol, *, now=None):
    """Perform ONLY signed GETs, limited to a complete past seven-day window."""
    if (broker.base_url != DEMO_API or broker.allow_orders is not False
            or symbol not in ("BTCUSD","XAUTUSD")
            or root.name != ("btc-isolated" if symbol=="BTCUSD" else "gold-isolated")
            or root.is_symlink() or not root.is_dir()):
        raise ValueError("Signed isolated DEMO history source required")
    instant=now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    end=int(instant.timestamp()*1_000_000)
    start=end-WINDOW_US
    rows, overflow=_read_trades(root,start_us=start,cutoff_us=end)
    product=broker._request("GET","/v2/products/"+symbol)["result"]
    if (not isinstance(product,dict) or product.get("symbol")!=symbol
            or type(product.get("id")) is not int or product["id"]<=0):
        raise ValueError("Wrong broker product in performance report")
    # Both endpoints prove complete pagination, or they raise. No partial
    # account totals or 7-day strategy results are exposed.
    raw_fills=broker.product_fills(product["id"],start_time_us=start,end_time_us=end)
    raw_postings=broker.wallet_postings(start,end)
    fill_identity_probe=_signed_fill_uuid_alias_probe(raw_fills,raw_postings)
    fills=unique([normalize_fill(f) for f in raw_fills])
    postings=unique([normalize_posting(p) for p in raw_postings])
    if any(not start <= r["at_us"] <= end for r in fills+postings):
        raise ValueError("Evidence timestamp outside complete requested window")
    outcomes=[]; claimed={}; conflicted=set()
    for row in rows:
        item,owned=_trade_result(symbol,row,product,broker,fills,postings,start,end)
        if owned:
            for kind, ids in (("fill",owned[0]),("posting",owned[1])):
                for eid in ids:
                    key=(kind,eid)
                    if key in claimed:
                        conflicted.update((claimed[key],row["id"]))
                    else:
                        claimed[key]=row["id"]
        outcomes.append((row["id"],item))
    if conflicted:
        outcomes=[
            (key, dict(item,net_realized_pnl_usd=None,
                gross_realized_pnl_usd=None, fees_usd=None,funding_usd=None,
                is_net_realized_pnl=False,reconciliation_status="unverified",
                reason="broker_evidence_shared_between_trades")
                if key in conflicted else item)
            for key,item in outcomes]
    trades=[item for _,item in outcomes]
    verified=[r for r in trades if r["is_net_realized_pnl"]]
    pnl=[number(r["net_realized_pnl_usd"]) for r in verified]
    total=sum(pnl,Decimal(0))
    wins=sum(x>0 for x in pnl)
    losses=sum(x<0 for x in pnl)
    official_wallet, official_daily, official_wallet_status = _official_wallet_history(
        broker, postings, recent_start_us=start, end_us=end)
    official_trades, official_trade_status = _official_trade_history(
        broker, root, symbol, product, fills, postings,
        recent_start_us=start, end_us=end)
    return {
        "status":"complete_broker_window", "symbol":symbol,
        "source":"signed_delta_india_demo_readonly",
        "as_of":instant.isoformat(), "window_start":_utc(start),
        "window_days":WINDOW_DAYS,"is_account_net_realized_pnl":False,
        "is_verified_strategy_profitability":False,
        "history_truncated":overflow,
        # Complete through a verified historical-gap fetch, or withheld.
        "official_since_inception_wallet":official_wallet,
        "official_ist_daily_wallet":official_daily,
        "official_since_inception_status":official_wallet_status,
        "official_inception":_utc(OFFICIAL_INCEPTION_US),
        "official_wallet_date_basis":"signed_broker_posting_time",
        "official_wallet_can_include_carry_in_settlements":True,
        "official_trade_date_basis":"fire_request_recorded_at_ist",
        "official_trade_excludes_pre_inception_requests":True,
        "wallet":_cashflows(postings,start_us=start,end_us=end),
        "cashflow_series":_cashflow_buckets(postings,start_us=start,end_us=end),
        "trade_distribution":_trade_distribution(trades,truncated=overflow),
        "signed_fill_count":len(fills),
        "signed_wallet_posting_count":len(postings),
        "fill_identity_diagnostics":fill_identity_probe,
        "fire_trade_count_in_window":len(trades),
        "broker_reconciled_closed_trades":len(verified),
        "unverified_or_open_trades":len(trades)-len(verified),
        "verified_subset_net_usd":_amount(total) if verified and not overflow else None,
        "verified_subset_win_rate_pct":_amount(Decimal(wins)*100/len(verified)) if verified and not overflow else None,
        "verified_subset_wins":wins,
        "verified_subset_losses":losses,
        "official_trade_cohorts": (
            official_trades if official_trades is not None else
            _verified_trade_cohorts(
                trades, start_us=start, end_us=end, truncated=overflow)),
        "official_trade_history_status": official_trade_status,
        "trade_rows":trades[:40],
        "warning":"Account wallet cash flow is not attributable FIRE net P&L. "
                  "Only completely reconciled closed FIRE outcomes are counted; "
                  "unverified trade profit remains unknown.",
    }


def _local_attempt_activity(root):
    """Fresh read-only activity counters, separate from broker P&L evidence."""
    result = {"status": "unavailable", "recorded_attempts": None,
              "rejected_attempts": None, "verified_flat_attempts": None,
              "active_or_unresolved_attempts": None,
              "latest_at": None, "latest_status": None,
              "is_verified_trade_pnl": False}
    if root.is_symlink() or root.name not in ("btc-isolated", "gold-isolated"):
        return result
    filename = "fire-ops.sqlite" if root.name == "btc-isolated" else "fire-xaut.sqlite"
    try:
        with closing(_sqlite(root / filename)) as db:
            counts = dict(db.execute(
                "SELECT status,COUNT(*) FROM fire_requests GROUP BY status").fetchall())
            latest = db.execute(
                "SELECT created_at,status FROM fire_requests "
                "ORDER BY created_at DESC,rowid DESC LIMIT 1").fetchone()
        total = sum(counts.values())
        closed = counts.get("flat_verified", 0)
        rejected = counts.get("rejected_no_order", 0)
        return {"status": "available", "recorded_attempts": total,
                "rejected_attempts": rejected,
                "verified_flat_attempts": closed,
                "active_or_unresolved_attempts": total-rejected-closed,
                "latest_at": str(latest[0]) if latest else None,
                "latest_status": str(latest[1])[:45] if latest else None,
                "is_verified_trade_pnl": False}
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return result


class IsolatedPerformanceDashboard:
    """Independently refreshes expensive signed broker histories every 5min."""

    def __init__(self, accounts, *, refresh_seconds=300):
        self.accounts=accounts
        self.refresh_seconds=max(120,int(refresh_seconds))
        self._lock=Lock()
        self._checked=float("-inf")
        self._updating=False
        self._report=self._blank()

    @staticmethod
    def _blank():
        return {"mode":"read_only","source":"isolated_signed_broker_performance",
                "checked_at":None,"window_days":WINDOW_DAYS,
                "accounts":{label:{"status":"loading"} for label in ACCOUNTS},
                "is_account_net_realized_pnl":False}

    def _account(self,label):
        dirname,symbol,*_=ACCOUNTS[label]
        root=self.accounts.root/dirname
        if root.is_symlink() or not root.is_dir():
            return {"status":"unavailable","reason":"private_account_scope_unavailable"}
        try:
            creds=self.accounts.credential_loader(self.accounts.keys/
                ("btc-demo-keys.env" if label=="BTC" else "gold-demo-keys.env"))
            child=self.accounts.client_factory(
                api_key=creds["DELTA_DEMO_API_KEY"],
                api_secret=creds["DELTA_DEMO_API_SECRET"],allow_orders=False)
            parent=self.accounts.client_factory(
                api_key=os.environ.get("DELTA_DEMO_API_KEY"),
                api_secret=os.environ.get("DELTA_DEMO_API_SECRET"),allow_orders=False)
            if (child.base_url!=DEMO_API or parent.base_url!=DEMO_API
                    or child.allow_orders is not False or parent.allow_orders is not False):
                raise ValueError("Read-only Delta demo identities required")
            prefs=child._request("GET","/v2/users/trading_preferences",auth=True)["result"]
            if not isinstance(prefs,dict):
                raise ValueError("Signed child identity missing")
            mode=_parent_signed_subaccount_mode(
                _user_id(prefs.get("user_id")),prefs.get("margin_mode"),
                parent_exchange=parent,expected_label=label)
            if mode!="isolated":
                raise ValueError("Signed child isolation unverified")
            return collect_account_performance(child,root,symbol)
        except Exception:
            return {"status":"unavailable","reason":"signed_history_or_reconciliation_unavailable",
                    "is_account_net_realized_pnl":False}

    def refresh(self):
        result=self._blank()
        result["checked_at"]=datetime.now(timezone.utc).isoformat()
        for label in ACCOUNTS:
            result["accounts"][label]=self._account(label)
        with self._lock:
            self._report=result
            self._updating=False
        return result

    def snapshot(self):
        with self._lock:
            if not self._updating and time.monotonic()-self._checked>=self.refresh_seconds:
                self._checked=time.monotonic()
                self._updating=True
                Thread(target=self.refresh,daemon=True).start()
            report = dict(self._report)
            updating = self._updating
        checked = report.get("checked_at")
        try:
            age = max(0, int((datetime.now(timezone.utc) -
                              datetime.fromisoformat(checked)).total_seconds()))
        except (ValueError, TypeError):
            age = None
        stale = age is None or age > max(self.refresh_seconds*2, 600)
        report["age_seconds"] = age
        report["stale"] = stale
        report["refreshing"] = updating
        report["refresh_status"] = ("refreshing" if updating else
                                    "loading" if checked is None else
                                    "stale" if stale else "fresh")
        # Local receipt counters can be newer than an expensive signed broker
        # report. Their counts never represent wins, P&L, or broker fills.
        report["attempt_activity"] = {
            label: _local_attempt_activity(self.accounts.root / ACCOUNTS[label][0])
            for label in ACCOUNTS}
        return report
