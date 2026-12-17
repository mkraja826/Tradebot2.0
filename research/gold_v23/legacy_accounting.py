"""Discover pre-backlog flat closures. Only the existing enrichment path may assign P&L."""
from contextlib import closing
from . import shadow_trading as sh, broker_observation as bo
from .execution_contract import ident, equal
from .historical_recovery import BoundedReader


def candidates(journal):
    from .demo_execution import OWNERS
    with closing(journal.connect(True)) as db:
        db.execute("BEGIN")
        journal.state(db)
        for cid, raw, payload in db.execute("""
                SELECT c.entry_id,c.payload,m.payload FROM closed c JOIN commands m ON c.entry_id=m.id
                WHERE m.kind='entry' AND m.status='resolved' ORDER BY c.rowid"""):
            try:
                row, command = sh.loads(raw), sh.loads(payload)
                if (not ident(cid) or row["entry_id"] != cid or row["status"] != "flat_attribution_unverified"
                        or row.get("accounting_backlog") is not None or row.get("accounting_enrichment") is not None
                        or any(row.get(key) is not None for key in ("net_usd","funding_paid","exit_fees","review","exchange_exit_at"))
                        or row["family"] != command["family"] or row["version"] != OWNERS[row["family"]]
                        or command["version"] != row["version"]):
                    continue
                wire = command["wire"]
                p = wire["payload"]
                if (wire["method"] != "POST" or wire["path"] != "/v2/orders"
                        or p["client_order_id"] != cid or p["product_id"] != journal.scope.product_id
                        or p["reduce_only"] is not False or p["side"] not in ("buy","sell")
                        or p["bracket_stop_trigger_method"] != "mark_price" or p["order_type"] != "market_order"
                        or type(command["at"]) is not int or not 0 < command["at"] < row["closed_observed_at"]
                        or not 0 < row["filled"] <= p["size"]):
                    continue
                yield cid,raw,payload,row,command
            except (ValueError,KeyError,TypeError,AttributeError):
                continue


def discover(journal, broker, candidate, now, budget):
    """No writer lock over network I/O. Compare both source rows again before publication."""
    from recover_trading.broker import DeltaDemo, DEMO_API
    if type(broker) is not DeltaDemo or DEMO_API != bo.DEMO_ENDPOINT:
        raise ValueError("demo_only")
    cid,raw,payload,row,command = candidate
    scope = journal.scope
    p = command["wire"]["payload"]
    anchor,end = command["at"],row["closed_observed_at"]
    if not anchor < end <= now:
        raise ValueError("legacy_time_invalid")
    reader = BoundedReader(broker,budget)
    wallets = [a for a in reader.wallet()["result"] if a.get("asset_symbol") == "USD"]
    if len(wallets)!=1 or str(wallets[0]["user_id"])!=scope.account_id:
        raise ValueError("legacy_wallet_mismatch")
    entry = bo.lookup_order(reader,scope,client_id=cid,start_time_us=max(1,anchor-60)*1000000,
                            end_time_us=int(bo.dec(end)*1000000))
    product = entry.get("product") or {}
    units = bo.number(product["contract_value"])
    if (units <= 0 or entry["client_order_id"]!=cid or str(entry["user_id"])!=scope.account_id
            or entry["product_id"]!=scope.product_id or entry["product_symbol"]!=scope.symbol
            or entry["side"]!=p["side"] or entry["reduce_only"] is not False
            or not anchor <= bo.stamp(entry["created_at"]) <= end
            or bo.integer(entry["size"])!=p["size"] or entry["state"] not in ("closed","cancelled")
            or any(bo.dec(entry[k])!=bo.dec(p[k]) for k in ("bracket_stop_loss_price","bracket_take_profit_price"))):
        raise ValueError("legacy_order_mismatch")
    b = dict(status="pending", anchor=anchor,upper_bound=end,side=1 if p["side"]=="buy" else -1,
             contracts=p["size"],stop=bo.number(p["bracket_stop_loss_price"]),
             target=bo.number(p["bracket_take_profit_price"]),protective_ids=(),reduction_clients=(),
             filled=row["filled"],entry_order_id=bo.integer(entry["id"]),
             entry_price=bo.number(entry["average_fill_price"]),entry_fee=row["entry_fee"],
             contract_units=units,attempts=0,next_retry_at=now)
    if row.get("entry_price") is not None and not equal(row["entry_price"],b["entry_price"]):
        raise ValueError("legacy_entry_conflict")
    with closing(journal.connect()) as db,db:
        db.execute("BEGIN IMMEDIATE")
        journal.state(db)
        if db.execute("SELECT payload FROM commands WHERE id=? AND kind='entry' AND status='resolved'",(cid,)).fetchone()!=(payload,):
            return False
        row["accounting_backlog"]=b
        return db.execute("UPDATE closed SET payload=? WHERE entry_id=? AND payload=?",
                          (sh.dumps(row),cid,raw)).rowcount==1
