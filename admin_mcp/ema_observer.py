"""Optional read-only supplement for recover-ema-reporting.service, never the engine.

Run with /usr/bin/python3 -IB as recovertrading using the reporting service's
environment files. No arguments prints the sanitized observation for review.
--publish atomically updates a separate file in its existing report directory.
"""
from datetime import datetime, timezone
from decimal import Decimal
import json
import os
from pathlib import Path
import pwd
import sys
import tempfile
import time


def capture():
    import ema_runtime as rt
    rt.require(os.getuid() == pwd.getpwnam("recovertrading").pw_uid)
    profile = rt.active_profile()
    rt.require(profile is not None and rt.inventory_matches(profile))
    release = rt.release_path(profile)
    sys.path.insert(0, str(release))
    from clean_gold.demo_reader import DemoReader
    from clean_gold.runtime_config import RuntimeConfig
    from clean_gold.exchange import GoldMarket
    from clean_gold.scheduler import latest_bar
    from clean_gold.strategy import direction, eligible
    from clean_gold.indicators import snapshot
    from clean_gold.order_plan import plan
    from recover_trading.broker import DeltaDemo, DEMO_API
    from tradebot.delta import DeltaDemo as Market

    st = rt.service()
    pid = int(st["MainPID"])
    rt.require(pid > 0 and st["ActiveState"] == "active" and
               Path(f"/proc/{pid}/cwd").resolve(strict=True) == release)
    hb = json.loads(rt.trusted(Path("/var/lib/recover-gold-clean/ema_status.json"), os.getuid(), 65536))
    rt.require(hb["pid"] == pid and hb["mode"] == "demo_ema_multiframe"
               and hb["symbol"] == "XAUTUSD" and rt.fresh(hb["timestamp"], time.time()))
    c = RuntimeConfig(os.environ["RECOVER_GOLD_V2_ACCOUNT"], int(os.environ["GOLD_DEMO_PRODUCT_ID"]))
    rt.require(c.product_id == 181689 and DEMO_API == "https://cdn-ind.testnet.deltaex.org")
    client = DeltaDemo(os.environ["RECOVER_GOLD_DEMO_KEY"], os.environ["RECOVER_GOLD_DEMO_SECRET"])
    reader = DemoReader(client, account_id=c.account_id, product_id=c.product_id)
    s = reader.snapshot(leverage=c.leverage, lot_step=c.lot_step, min_lots=c.min_lots)
    usd, = [r for r in client.wallet()["result"] if r["asset_symbol"] == "USD"]
    rt.require(str(usd["user_id"]) == c.account_id)
    start, end = latest_bar(datetime.fromtimestamp(hb["timestamp"], timezone.utc), c.execution_frame)
    data = dict(rt.SCOPE, pid=pid, commit=profile.commit, manifest=profile.manifest, strategy=profile.strategy,
                heartbeat=hb["timestamp"], decision=rt.label(hb["controller"]["status"]),
                session_open=eligible(end, None, True), product_id=c.product_id,
                tick_size=str(s.tick_size), contract_size=str(s.contract_size),
                balance_usd=str(usd["balance"]), contracts=s.signed_size,
                account_suffix=c.account_id[-4:], bar_open=int(start.timestamp()))
    # Query the existing journal read-only. A closed entry can leave a live
    # position. Requested bracket levels are not active exchange orders.
    try:
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect("file:/var/lib/recover-gold-clean/orders.sqlite?mode=ro",
                                     uri=True, timeout=0.1)) as db:
            db.execute("PRAGMA query_only=ON")
            row = db.execute("SELECT payload,acknowledgement FROM demo_orders "
                             "WHERE acknowledgement IS NOT NULL ORDER BY rowid DESC LIMIT 1").fetchone()
        if row:
            order, ack = map(json.loads, row)
            rt.require(order["product_id"] == c.product_id and order["reduce_only"] is False
                       and order["client_order_id"] == ack["client_id"])
            if ack["filled"] > 0:
                data["last_entry"] = dict(side=order["side"], order_state=ack["state"],
                    filled=str(ack["filled"]), average_fill=str(ack["average_fill"]),
                    requested_stop=str(order["bracket_stop_loss_price"]),
                    requested_target=str(order["bracket_take_profit_price"]))
    except Exception as exc:
        data["journal_error"] = type(exc).__name__
    # Do not infer the engine's nested rejection from a reconstructed scan.
    try:
        market = GoldMarket(Market(allow_orders=False))
        pairs, atr = snapshot(market.frames(start), start)
        side = direction(pairs)
        data.update(ema50={tf: [str(v) for v in pair] for tf, pair in zip(("15m","1h","4h"), pairs)},
                    alignment=side or "neutral", atr15m=str(atr), multiplier=str(c.atr_multiplier))
        if side and atr:
            # Only the distance is independent of the reference price.
            # Use a confirmed tick-aligned close, never round the live mark.
            levels = plan(side, pairs[0][0], atr, s.tick_size, c.atr_multiplier)
            data["fixed_stop_distance"] = str(levels["stop_distance"])
    except Exception as exc:
        data["market_error"] = type(exc).__name__
    try:
        active = reader.complete_order_observation()
        rt.require(all(r["product_id"] == c.product_id for r in active))
        data["active_count"] = len(active)
        data["active"] = [{k: str(row[k]) for k in ("side","size","order_type","stop_order_type",
                          "stop_price","limit_price","state") if row.get(k) is not None} for row in active[:20]]
        positions = client.margined_positions(c.product_id)
        if type(positions) is list and len(positions) == 1 and positions[0]["product_id"] == c.product_id:
            row = positions[0]
            data["position"] = {k: str(row[k]) for k in ("size","entry_price","realized_pnl",
                                "unrealized_pnl","liquidation_price") if row.get(k) is not None}
    except Exception as exc:
        data["orders_error"] = type(exc).__name__
    try:
        # Product history since this process started, not proof of strategy ownership.
        ticks = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19])
        boot = next(int(x.split()[1]) for x in Path("/proc/stat").read_text().splitlines() if x.startswith("btime "))
        since = boot + ticks / os.sysconf("SC_CLK_TCK")
        fills = reader.complete_fill_observation(start_time_us=int(since * 1e6))
        rt.require(all(f["product_id"] == c.product_id and f["settling_asset_symbol"] == "USD"
                       and f["side"] in ("buy","sell") for f in fills))
        rt.require(len(set(f["id"] for f in fills)) == len(fills))
        fills.sort(key=lambda f: f["created_at"], reverse=True)
        data.update(since=int(since), fill_count=len(fills),
                    fills=[{k: str(f[k]) for k in ("created_at","side","price","size","commission")}
                           for f in fills[:20]],
                    commission_usd=str(sum(Decimal(str(f["commission"])) for f in fills)))
        # Flat-to-flat product cash flow, excluding funding. Do not impute open cost basis.
        signed = [(1 if f["side"] == "sell" else -1)*int(f["size"]) for f in fills]
        if fills and not sum(signed) and s.flat:
            gross = sum(n*Decimal(str(f["price"])) for n, f in zip(signed, fills))*s.contract_size
            data.update(gross_fill_pnl_usd=str(gross),
                        after_commission_usd=str(gross-Decimal(data["commission_usd"])))
    except Exception as exc:
        data["fills_error"] = type(exc).__name__
    rt.require(rt.service() == st and rt.active_profile() == profile and rt.fresh(hb["timestamp"], time.time()))
    return dict(data, generated=time.time())


def publish(data, root):
    fd, name = tempfile.mkstemp(dir=root)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), 0o640)
        os.replace(name, root / "admin-detail.json")
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import ema_runtime
    try:
        if sys.argv[1:] == ["--publish"]:
            publish(capture(), ema_runtime.REPORTS)
        elif not sys.argv[1:]:
            print(json.dumps(capture(), allow_nan=False))
        else:
            raise ValueError()
    except Exception as exc:
        sys.exit("EMA reporting unavailable: " + type(exc).__name__)
