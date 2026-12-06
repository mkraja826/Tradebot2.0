"""Read-only settlement evidence for a single isolated BTC episode.

Do not infer flat boundaries, ownership or ledger finality from timestamps.
The caller supplies independently verified boundaries and owned order IDs.
The public wallet schema is documented; actual demo ledger semantics must
still be commissioned before this adapter is allowed to feed recovery.
"""
from decimal import Decimal, InvalidOperation
from uuid import UUID
from btc_v2_research.demo_broker_journal import stamp
from btc_v2_research.demo_commission_service import check_evidence
from btc_v2_research.demo_product_commission import verify_product

DAY_US = 86_400_000_000
TRADING_TYPES = {"cashflow", "commission", "funding"}
NON_TRADING_TYPES = {"deposit", "withdrawal", "sub_account_transfer",
                     "withdrawal_cancellation", "external_deposit"}


def money(value):
    if isinstance(value, bool):
        raise ValueError("invalid_money")
    try:
        v = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("invalid_money") from None
    if not v.is_finite():
        raise ValueError("invalid_money")
    return v


def wallet_identity(row):
    """Accept documented numeric IDs or observed demo UUIDs, never an empty ID."""
    if row.get('uuid') is not None:
        raw = row['uuid']
        if not isinstance(raw, str):
            raise ValueError('invalid_wallet_uuid')
        return ('uuid', str(UUID(raw)))
    if type(row.get('id')) is int and row['id'] > 0:
        return ('id', row['id'])
    raise ValueError('missing_wallet_identity')


def fetch_wallet_window(transport, evidence, *, start_us, end_us, now, identity_authorization=None):
    """Fetch complete bounded USD pages using the existing demo account binding.

    A successful read proves observed coverage, not that delayed postings
    cannot occur. No order methods or persistent recovery writes are used.
    """
    if (type(start_us) is not int or type(end_us) is not int or
            not 0 < start_us < end_us <= int(now * 1_000_000) or
            end_us - start_us > 7 * DAY_US):
        raise ValueError("invalid_wallet_window")
    wallet = transport.get("/v2/wallet/balances")
    check_evidence(evidence, wallet, now=now, identity_authorization=identity_authorization)
    usd = [row for row in wallet if row.get("asset_symbol") == "USD"]
    if len(usd) != 1 or type(usd[0].get("asset_id")) is not int or usd[0]["asset_id"] <= 0:
        raise ValueError("unverified_usd_asset")
    asset_id = usd[0]["asset_id"]
    product = transport.get("/v2/products/BTCUSD")
    verify_product(product)
    if money(product["contract_value"]) != Decimal("0.001"):
        raise ValueError("unexpected_contract_value")
    rows, seen = [], {}
    start = start_us
    while start <= end_us:
        end = min(end_us, start + DAY_US - 1)
        page = transport.pages("/v2/wallet/transactions", {
            "asset_ids": str(asset_id), "start_time": start, "end_time": end})
        if not isinstance(page, list):
            raise ValueError("invalid_wallet_page")
        for row in page:
            identity = wallet_identity(row)
            if (row.get("asset_id") != asset_id or
                    not start <= stamp(row["created_at"]) <= end or
                    ("user_id" in row and str(row["user_id"]) != str(evidence["btc_id"]))):
                raise ValueError("wallet_row_scope_mismatch")
            if identity in seen:
                if seen[identity] != row:
                    raise ValueError("conflicting_wallet_row")
                continue
            seen[identity] = row
            rows.append(row)
        start = end + 1
    # Recheck the account after pagination.
    check_evidence(evidence, transport.get("/v2/wallet/balances"),
                   now=now, identity_authorization=identity_authorization)
    return dict(account_id=str(evidence["btc_id"]), asset_id=asset_id,
                start_us=start_us, end_us=end_us, complete=True, rows=rows)


def settle_episode(*, account_id, episode, fills, orders, wallet_window,
                   flat_before_verified, flat_after_verified, ownership_verified,
                   posting_finality_verified, broker_window_complete,
                   ledger_semantics_verified, tolerance="0.000001"):
    """Verify one fully closed, non-overlapping, engine-owned linear BTC trade.

    Gross and fees come from fills; cashflow and commission totals must agree
    with the signed wallet ledger. Funding is counted once, including credits.
    Ambiguous posting boundaries or unsupported adjustments withhold settlement.
    All verification flags must be supplied by the trusted commissioning caller.
    """
    flags = (flat_before_verified, flat_after_verified, ownership_verified,
             posting_finality_verified, broker_window_complete, ledger_semantics_verified)
    if not all(flag is True for flag in flags):
        return {"status": "unverified_evidence", "execution_effect": "none"}
    try:
        if not account_id or episode["account_id"] != account_id or wallet_window["account_id"] != account_id:
            raise ValueError("account_mismatch")
        if episode["symbol"] != "BTCUSD" or wallet_window["complete"] is not True:
            raise ValueError("scope_or_coverage")
        start, end = episode["start_us"], episode["end_us"]
        if (type(start) is not int or type(end) is not int or
                not 0 < wallet_window["start_us"] <= start < end <= wallet_window["end_us"]):
            raise ValueError("incomplete_episode_window")
        if not episode["id"] or type(episode["sequence"]) is not int or episode["sequence"] <= 0:
            raise ValueError("invalid_episode_identity")
        risk = money(episode["initial_risk_usd"])
        if risk <= 0:
            raise ValueError("invalid_initial_risk")
        tol = money(tolerance)
        if not Decimal(0) <= tol <= Decimal("0.00001"):
            raise ValueError("invalid_tolerance")
        order_map = {o["id"]: o for o in orders}
        if len(order_map) != len(orders):
            raise ValueError("duplicate_order")
        entry_id = episode["entry_order_id"]
        exit_ids = set(episode["exit_order_ids"])
        if not exit_ids or entry_id in exit_ids:
            raise ValueError("ambiguous_order_lineage")
        allowed = exit_ids | {entry_id}
        if not allowed.issubset(order_map):
            raise ValueError("missing_owned_order")
        seen, open_quantity, closed_quantity = set(), 0, 0
        entry_value = exit_value = fees = Decimal(0)
        side = episode["side"]
        if side not in ("buy", "sell"):
            raise ValueError("invalid_side")
        opposite = "sell" if side == "buy" else "buy"
        last_time = -1
        for f in sorted(fills, key=lambda f: (f["filled_at_us"], f["id"])):
            ts = f["filled_at_us"]
            if not start < ts < end:
                raise ValueError("fill_at_or_outside_boundary")
            if f["id"] in seen or f["order_id"] not in allowed:
                raise ValueError("duplicate_or_unattributed_fill")
            seen.add(f["id"])
            if ts < last_time or f["symbol"] != "BTCUSD" or f["product_id"] != 84 or f["settlement"] != "USD":
                raise ValueError("foreign_fill")
            last_time = ts
            q, price, fee = f["quantity"], money(f["price"]), money(f["commission_usd"])
            if type(q) is not int or q <= 0 or price <= 0 or fee < 0:
                raise ValueError("invalid_fill_economics")
            order = order_map[f["order_id"]]
            if (order["product_id"] != 84 or order["symbol"] != "BTCUSD" or
                    order["side"] != f["side"]):
                raise ValueError("order_fill_scope_mismatch")
            fees += fee
            if f["order_id"] == entry_id:
                if closed_quantity or f["side"] != side or order["reduce_only"] is not False:
                    raise ValueError("unsupported_entry_sequence")
                open_quantity += q
                entry_value += q * price
            else:
                if f["side"] != opposite or order["reduce_only"] is not True:
                    raise ValueError("unsupported_exit_sequence")
                closed_quantity += q
                exit_value += q * price
                if closed_quantity > open_quantity:
                    raise ValueError("position_flip_or_missing_entry")
        if not open_quantity or closed_quantity != open_quantity:
            raise ValueError("not_fully_closed")
        gross = (exit_value-entry_value) * Decimal("0.001") * (1 if side == "buy" else -1)
        ledger = {k: Decimal(0) for k in TRADING_TYPES}
        ids = set()
        for row in wallet_window["rows"]:
            ts = stamp(row["created_at"])
            if not wallet_window["start_us"] <= ts <= wallet_window["end_us"]:
                raise ValueError("ledger_row_outside_coverage")
            identity = wallet_identity(row)
            if (identity in ids or
                    row["asset_id"] != wallet_window["asset_id"] or
                    ("user_id" in row and str(row["user_id"]) != account_id)):
                raise ValueError("duplicate_or_foreign_ledger_row")
            ids.add(identity)
            if not start <= ts <= end:
                continue
            kind = row["transaction_type"]
            if kind in NON_TRADING_TYPES and row.get("product_id") in (None, 0):
                continue
            if row.get("product_id") != 84 or kind not in TRADING_TYPES or ts in (start, end):
                raise ValueError("ambiguous_or_unsupported_ledger_row")
            ledger[kind] += money(row["amount"])
        if abs(ledger["cashflow"]-gross) > tol or abs(ledger["commission"]+fees) > tol:
            raise ValueError("fill_ledger_mismatch")
        net = gross - fees + ledger["funding"]
        return dict(status="verified", account_id=account_id, symbol="BTCUSD",
                    episode_id=episode["id"], sequence=episode["sequence"],
                    gross_pnl=str(gross), fees=str(fees), funding=str(ledger["funding"]),
                    net_pnl=str(net), initial_risk_usd=str(risk), reconciled=True,
                    fully_closed=True, execution_effect="none")
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return {"status": "settlement_withheld", "execution_effect": "none"}


def apply_verified_settlement(adapter, result, *, market_recovered):
    if result.get("status") != "verified":
        return {"status": "settlement_not_verified", "execution_effect": "none"}
    return adapter.record_close(**{k: result[k] for k in (
        "account_id", "symbol", "sequence", "net_pnl", "initial_risk_usd",
        "reconciled", "fully_closed")}, market_recovered=market_recovered)
