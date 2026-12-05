import json
import urllib.request
from typing import Literal
from mcp.server.fastmcp import FastMCP

server = FastMCP(
    "Recover Trading",
    instructions="Read-only Recover Trading demo analytics."
)

Market = Literal["BTCUSD", "XAUTUSD"]
URL = "http://127.0.0.1:18766/api/overview"

def read_market(symbol):
    if symbol not in ("BTCUSD", "XAUTUSD"):
        raise ValueError("Unsupported market")
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({})
    )
    with opener.open(URL, timeout=30) as r:
        data = json.load(r)
    for market in data["markets"]:
        if market.get("symbol") == symbol:
            return market
    raise ValueError("Market unavailable")

CURRENT_URL = "http://127.0.0.1:18766/api/current-execution"
DECEMBER_START = 1796063400

def read_current(symbol):
    import time
    if symbol not in ("BTCUSD", "XAUTUSD"):
        raise ValueError("Unsupported market")
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(CURRENT_URL, timeout=15) as r:
            data = json.load(r)
        if data.get("start") != DECEMBER_START or data.get("stale") is not False or not 0 <= time.time()-data["generated"] <= 90:
            return {"symbol":symbol,"available":False,"status":"stale_or_wrong_window","execution_effect":"none"}
        market=next(m for m in data["markets"] if m["symbol"]==symbol)
        if market.get("available") is not True:
            return {"symbol":symbol,"available":False,"status":"source_unavailable","execution_effect":"none"}
        if not isinstance(market.get("performance"),dict):
            return {"symbol":symbol,"available":False,"status":"performance_unavailable","execution_effect":"none"}
        return {**market,"generated":data["generated"],"start":DECEMBER_START,"execution_effect":"none"}
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        return {"symbol":symbol,"available":False,"status":"current_feed_unavailable","execution_effect":"none"}

def wallet_report(m):
    import time
    w=m.get("wallet_report") or {}
    if w.get("status")!="signed_wallet_and_postings_observed":
        return {"status":"unavailable_or_stale","execution_effect":"none"}
    if w.get("start_us")!=DECEMBER_START*1000000 or w.get("account_identity_matches_engine") is not True or not 0<=time.time()-w.get("generated",0)<=660:
        return {"status":"unavailable_or_stale","execution_effect":"none"}
    fields=("status","observed_at","generated","start_us","end_us","equity_usd","wallet_balance_usd","available_balance_usd","posting_count","non_usd_postings","posting_totals_usd","posting_counts","net_posted_trading_cashflow_usd","other_posting_types","opening_equity_verified","account_identity_matches_engine","margin_mode_evidence","wallet_reconciliation_status")
    return {**{k:w.get(k) for k in fields},"execution_effect":"none","limitations":["Authenticated child-account postings; not independently reconciled to December opening equity.","Posted cash flow includes funding and commissions at posting time, including open positions. Do not add it to closed-position profit.","Main account excluded; margin mode not independently attested by this adapter."]}

def current_limits(m):
    return [
        "Closed positions by close time from December 1 2026 00:00 IST; carry-in positions may be included.",
        m["performance"]["basis"],
        "Wallet ledger, funding and account equity are not reconciled.",
        "Closed-P&L drawdown is not equity drawdown; journal coverage may be bounded."
    ]

@server.tool()
def performance_summary(symbol: Market) -> dict:
    """Read current December demo performance from the shared dashboard reporting feed."""
    m=read_current(symbol)
    if not m.get("available"):return m
    p=dict(m["performance"]);p.pop("episodes",None)
    return {"symbol":symbol,"engine":m["engine"],"status":"observed_closed_position_results","start":m["start"],"generated":m["generated"],"currency":"USD","history_complete":m.get("history_complete"),"performance":p,"analytics":p,"department_telemetry":{k:m.get(k) for k in ("observed_at","status","decision","position_count","open_order_count","protection","positions")},"recorded_fills":len(m.get("fills",[])),"wallet_report":wallet_report(m),"limitations":current_limits(m),"execution_effect":"none"}

@server.tool()
def trade_history(symbol: Market) -> dict:
    """Read matched closed-position episodes from December 1 2026 IST onward."""
    m=read_current(symbol)
    if not m.get("available"):return m
    from datetime import datetime,timezone
    def iso(x):return datetime.fromtimestamp(x,timezone.utc).isoformat()
    trades=[{**e,"opened":iso(e["opened"]),"closed":iso(e["closed"])} for e in m["performance"]["episodes"]]
    return {"symbol":symbol,"engine":m["engine"],"status":"observed_closed_position_results","start":m["start"],"generated":m["generated"],"trades":trades,"history_complete":m.get("history_complete"),"limitations":current_limits(m),"execution_effect":"none"}

@server.tool()
def ai_learning(symbol: Market) -> dict:
    """Read Kimi reviews and outcome learning."""
    m = read_market(symbol)
    return {
        "symbol": symbol,
        "data_scope": "legacy research archive; not current December engine learning",
        "kimi_review": m.get("kimi_review"),
        "outcome_learning": m.get("outcome_learning")
    }

@server.tool()
def strategy_performance(symbol: Market) -> dict:
    """Read strategy evidence and regime performance."""
    m = read_market(symbol)
    return {
        "symbol": symbol,
        "data_scope": "legacy research archive; not current December strategy performance",
        "strategy": m.get("strategy_evidence"),
        "regimes": m.get("regime_performance")
    }


def department_telemetry(m):
    import time
    h = m.get("heartbeat") or {}
    stamp = h.get("timestamp")
    age = int(time.time()) - stamp if isinstance(stamp, int) else None
    shadow = m.get("management_shadow") or {}
    recent = []

    for row in (shadow.get("recent") or [])[:20]:
        r = row.get("result") or {}
        proposal = r.get("proposal") or {}
        diag = r.get("diagnostics") or {}

        recent.append({
            "id": row.get("id"),
            "created": row.get("created"),
            "status": row.get("status"),
            "action": proposal.get("action"),
            "stop_loss": proposal.get("stop_loss"),
            "take_profit": proposal.get("take_profit"),
            "contracts": proposal.get("contracts"),
            "elapsed_ms": diag.get("elapsed_ms"),
            "usage": diag.get("usage"),
            "error": r.get("response_error") or r.get("error")
        })

    return {
        "entry_model": h.get("entry_model"),
        "management_model": h.get("management_model"),
        "heartbeat_age_seconds": age,
        "heartbeat_fresh": age is not None and 0 <= age <= 180,
        "worker_status": h.get("status"),
        "management_execution": h.get("management_execution"),
        "management_report": m.get("management_report"),
        "recent_proposals": recent,
        "management_attempts": m.get("management_attempts"),
        "execution_effect": "none"
    }


import sys
sys.path.insert(0, "/opt/recover-mcp/research-ca3510a")

from recover_trading.tb2_intelligence_tools import register

register(
    server,
    data_dir="/var/lib/recover-mcp-snapshots/demo",
    learning_dir="/var/lib/recover-mcp-snapshots/outcome-learning",
    audit_file="/opt/recover-mcp/research-audit.json",
    current_reader=read_current,
    wallet_reader=wallet_report,
)


from recover_trading.tb2_backtest_tools import register_backtests
register_backtests(
    server,
    data_dir="/var/lib/recover-mcp-snapshots/demo",
    learning_dir="/var/lib/recover-mcp-snapshots/outcome-learning",
)

if __name__ == "__main__":
    from recover_trading.tb2_liquidation_tools import register_liquidation_tools
    register_liquidation_tools(server,
        data_dir='/var/lib/recover-mcp-snapshots/demo',
        liquidation_dir='/var/lib/recover-mcp-snapshots/liquidation')
    server.run(transport="stdio")
