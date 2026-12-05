"""Dashboard-only snapshot reader. Never grants broker or execution access."""
import json
import math
import time
from pathlib import Path

START = 1796063400
SYMBOLS = {"BTC": "BTCUSD", "GOLD": "XAUTUSD"}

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

def read_dashboard_exports(directory, *, now=None):
    """Return observed snapshots, not signed trade reconciliation."""
    now = time.time() if now is None else now
    current = _read(directory, "current.json", now, 110, "start", START)
    wallet = _read(directory, "wallet.json", now, 420, "start_us", START * 1_000_000)
    rows = current.get("markets") if current else None
    wallets = wallet.get("markets") if wallet else None
    accounts = {}
    for account, symbol in SYMBOLS.items():
        result = {"symbol": symbol, "status": "unavailable", "wallet": None,
                  "execution": None, "complete_strategy_pnl": None}
        accounts[account] = result
        w = wallets.get(symbol) if isinstance(wallets, dict) else None
        if not isinstance(w, dict) or w.get("account_identity_matches_engine") is not True or w.get("status") != "signed_wallet_and_postings_observed":
            continue
        result["wallet"] = {k: _number(w.get(k)) for k in (
            "equity_usd", "wallet_balance_usd", "available_balance_usd",
            "net_posted_trading_cashflow_usd")}
        result["wallet"]["basis"] = "account_postings_not_strategy_pnl"
        result["wallet"]["opening_equity_verified"] = w.get("opening_equity_verified") is True
        result["status"] = "wallet_observed"
        matches = [r for r in rows if isinstance(r, dict) and r.get("symbol") == symbol] if isinstance(rows, list) else []
        if len(matches) != 1:
            continue
        row = matches[0]
        observed = _number(row.get("observed_at"))
        if row.get("available") is not True or observed is None or not -30 <= now - observed <= 110:
            continue
        result["execution"] = {
            "status": row.get("status"), "protection_reported": row.get("protection"),
            "position_count": _number(row.get("position_count")),
            "open_order_count": _number(row.get("open_order_count")),
            "history_complete_reported": row.get("history_complete") is True,
        }
        result["status"] = "wallet_and_execution_observed"
    return {"mode": "read_only", "source": "existing_dashboard_exports",
            "is_mock": False, "start": START, "accounts": accounts,
            "stale": current is None or wallet is None}
