"""BTC V3 runtime. Read-only unless a root-provisioned passkey grant is valid.

No CLI enable flag or environment-variable arm exists. A grant binds revision,
account, acceptance artifacts, policy and expiry; fresh engine gates still apply.
"""
import argparse
import json
import os
from pathlib import Path
import shlex
import signal
import threading
import time
from decimal import Decimal
from datetime import datetime, timezone

from btc_v2_research.demo_transport import DemoTransport
from btc_v2_research.demo_product_commission import verify_product
from btc_v2_research.demo_live_candles import collect
from btc_v2_research.demo_market_context import market_context
from btc_v2_research.adaptive_signals import shadow_decision
from btc_v2_research.demo_takeover import inspect_bracket_protection
from btc_v2_research.demo_account_binding import Binding


def credentials(path):
    """Read only the two BTC fields; never inherit Gold credentials."""
    values = {}
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:]
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name in ("RECOVER_BTC_DEMO_KEY", "RECOVER_BTC_DEMO_SECRET"):
            parts = shlex.split(value)
            if len(parts) != 1 or not parts[0] or name in values:
                raise ValueError("invalid BTC credential field")
            values[name] = parts[0]
    return values["RECOVER_BTC_DEMO_KEY"], values["RECOVER_BTC_DEMO_SECRET"]


def protection_snapshot(positions, orders, mark):
    """Inspect existing protection, without adopting, amending or cancelling it."""
    mapped_positions = []
    for row in positions:
        size = Decimal(str(row["size"]))
        if not size.is_finite() or size != size.to_integral_value():
            raise ValueError("invalid position size")
        if size:
            mapped_positions.append(dict(symbol=row["product_symbol"],
                                         product_id=row["product_id"], size=str(size)))
    mapped_orders = []
    for row in orders:
        mapped_orders.append(dict(
            symbol=row["product_symbol"], product_id=row["product_id"],
            id=row["id"], reduce_only=row["reduce_only"], side=row["side"],
            size=row["unfilled_size"],
            kind={"stop_loss_order": "stop", "take_profit_order": "take_profit"}.get(
                row.get("stop_order_type"), "unknown"),
            trigger_method=row.get("stop_trigger_method"), trigger=row.get("stop_price")))
    candidate = inspect_bracket_protection(positions=mapped_positions, orders=mapped_orders, mark=mark)
    return dict(position_count=len(mapped_positions), open_order_count=len(mapped_orders),
                protection_status=candidate["reason"],
                protection_structure_verified=candidate["takeover_candidate"],
                account_identity_verified=False, orders_adopted=False)


def check_evidence(evidence, wallet, *, now=None,identity_authorization=None):
    """Compare current wallet with operator-provisioned independent UI evidence.

    Caller must supply the immutable systemd credential copied from the root-only
    operator record. A wallet observation is never used to invent expected IDs.
    """
    now = time.time() if now is None else now
    if evidence.get("source") != "https://demo.delta.exchange/app/account/subaccounts":
        raise ValueError("independent evidence source required")
    observed = datetime.fromisoformat(evidence["observed_utc"].replace("Z", "+00:00"))
    if evidence.get('binding_revoked',False) is not False:raise ValueError('identity_binding_revoked')
    durable=identity_authorization is not None and identity_authorization.durable_identity(evidence) is True
    if observed.tzinfo is None or now<observed.timestamp() or now-observed.timestamp()>86400 and not durable:
        raise ValueError("independent evidence expired")
    if (evidence.get("independent_ui_membership_observed") is not True
            or evidence.get("selected_account") != "Btc"
            or evidence.get("btc_margin_mode") != "isolated"
            or evidence.get("gold_margin_mode") != "isolated"):
        raise ValueError("incomplete independent evidence")
    binding = Binding(evidence["btc_id"], evidence["parent_id"], evidence["gold_id"])
    binding.check_wallet(wallet)
    return dict(account_identity_verified=True, parent_membership_verified=True,
                gold_main_isolation_verified=True,
                identity_evidence_source="independent_demo_ui_and_current_btc_wallet")


def cycle(transport, *, candle_collector=collect, evidence=None, intelligence=None, engine=None):
    report = dict(mode="read_only_commissioning", execution_eligible=False,
                  symbol="BTCUSD", required_leverage=20, allocation_per_entry="0",
                  account_identity_verified=False, parent_membership_verified=False,
                  gold_main_isolation_verified=False)
    # Evaluate market data independently from account commissioning failure.
    try:
        candles = candle_collector()
        context = market_context(**candles) if intelligence is None else intelligence.evaluate(candles)
        context["five"]=candles["five"]
        adaptive=shadow_decision(candles["five"],context)
        decision=adaptive["decision"]
        weighted=adaptive["evidence"]
        report.update(market_status=context["context"]["status"],
                      strategy=decision.get("strategy"), decision=decision["reason"],
                      weighted_coverage=weighted["coverage"], allocation_per_entry=decision["allocation"],
                      bullish_score=weighted["bullish"], bearish_score=weighted["bearish"],
                      observation_time=context["context"].get("asof",candles["asof"]),
                      raw_bullish=weighted["raw_bullish"],raw_bearish=weighted["raw_bearish"],
                      unavailable_features=[k for k, v in weighted["feature_details"].items()
                                            if v["status"] == "unavailable"])
        if 'intelligence_diagnostics' in context:
            report['intelligence_diagnostics']=context['intelligence_diagnostics']
    except Exception as exc:
        report.update(market_status="failed", market_error_type=type(exc).__name__)
    try:
        product = transport.get("/v2/products/BTCUSD")
        verify_product(product)
        leverage = transport.get("/v2/products/84/orders/leverage")
        leverage_ok = Decimal(str(leverage["leverage"])) == 20 and leverage["product_id"] == 84
        ticker = transport.get("/v2/tickers/BTCUSD")
        positions = transport.get("/v2/positions/margined")
        orders = transport.pages("/v2/orders", {"states": "open,pending"})
        wallet = transport.get("/v2/wallet/balances")
        if not isinstance(wallet, list) or not wallet:
            raise ValueError("missing wallet identity")
        identifiers = {str(row["user_id"]) for row in wallet}
        report.update(product_verified=True, leverage_verified=leverage_ok,
                      wallet_read_succeeded=True, single_wallet_account=len(identifiers) == 1,
                      **protection_snapshot(positions, orders, ticker["mark_price"]))
        if evidence is not None:
            try:
                report.update(check_evidence(evidence, wallet,identity_authorization=getattr(engine,'activation_provider',None)))
            except Exception as exc:
                report["identity_evidence_error_type"] = type(exc).__name__
    except Exception as exc:
        report.update(account_snapshot_status="failed", account_error_type=type(exc).__name__)
    else:
        report["account_snapshot_status"] = "observed"
    report["blockers"] = ["production_execution_acceptance_incomplete"]
    if not report["account_identity_verified"]:
        report["blockers"].append("independent_account_identity_and_parent_evidence_required")
    if not report["gold_main_isolation_verified"]:
        report["blockers"].append("gold_main_account_isolation_unverified")
    if intelligence is not None:
        report["intelligence_error_type"]=intelligence.error_type
        report["exchange_completeness_verified"]=False
    if engine is not None:
        try:
            history=getattr(engine,"broker_history",None)
            if history is not None:
                report['broker_journal_status']='reading'
                observed=history.sync()
                report['broker_journal_status']=observed['status']
                report['broker_journal_current']=observed['current']
                if not observed['current']:
                    report.update(engine_status='blocked',blockers=['broker_history_catching_up'])
                    return report
            provider=getattr(engine,"activation_provider",None)
            approved=provider is not None and provider.active()
            report["activation_status"]="approved" if approved else "approval_required"
            report["mode"]="authorized_demo_execution" if approved else "read_only_commissioning"
            snapshot=engine.snapshot()
            report.update(entry_sizing_verified=snapshot["sizing"]["entry_sizing_verified"],
                          settlement_verified=snapshot["sizing"]["settlement"]=="USD",
                          available_margin_verified=snapshot["sizing"]["quantity"]>0)
            # Optional V3.2 settlement bridge. No default service activation.
            settlement=getattr(engine,"settlement_runtime",None)
            if settlement is not None:
                # Reconcile durable flat state first; never enroll an unresolved close.
                if not snapshot["positions"] and not snapshot["orders"]:
                    flat=engine.reconcile(snapshot)
                    if flat.get("status")=="flat":
                        if getattr(engine,"v32_revision",None) is not None and settlement.checkpoint._checkpoint() is None:
                            from btc_v2_research.loss_runtime_composition import reviewed_bootstrap
                            baseline=reviewed_bootstrap(engine,snapshot,now=engine.clock())
                            report["v32_baseline_status"]=baseline.get("status")
                            report["v32_baseline_reason"]=baseline.get("reason")
                        settled=settlement.refresh(snapshot)
                        report["v32_settlement_status"]=settled.get("status")
                        report["v32_settlement_ready"]=settled.get("ready") is True
                        report["v32_settlement_reason"]=settled.get("reason")
                        for key in ("pending_funding","risk_multiplier","funding_backlog_empty"):
                            if key in settled:report["v32_"+key]=settled[key]
                    else:
                        report["v32_settlement_status"]="withheld"
                        report["v32_settlement_ready"]=False
                        report["v32_settlement_reason"]="flat_reconciliation_pending"
                else:
                    report["v32_settlement_status"]="position_management"
                    report["v32_settlement_ready"]=False
            outcome=engine.cycle(snapshot,context) if report.get("market_status")=="observed" else engine.reconcile(snapshot)
            report["engine_status"]=outcome.get("status",outcome.get("event"))
            for key in ("conditions","failed_conditions","selected_quantity","cooldown_remaining","immediate_confirmation","allocation_per_entry","strategy","decision","recovery_status"):
                if key in outcome:report[key]=outcome[key]
            report["execution_eligible"]=bool(approved and outcome.get("execution_eligible") is True)
            saved=engine.journal.state("position")
            report["orders_adopted"]=bool(saved and saved.get("adoption_fingerprint"))
            report["legacy_recovery_policy"]=saved.get("legacy_recovery_policy") if saved else None
            report["original_position_risk_verified"]=bool(saved and saved.get("initial_risk"))
            report["blockers"]=["activation_approval_required"] if not approved else []
            if saved and saved.get("legacy_recovery_policy")=="preserve_until_flat":
                report["blockers"].append("legacy_position_preserve_until_flat")
        except Exception as exc:
            report["engine_error_type"]=type(exc).__name__
            report["engine_status"]="blocked"
            if report.get('broker_journal_status')=='reading':
                report['broker_journal_status']='failed'
                report['blockers']=['broker_history_unavailable']
            engine.qa("cycle_failure",error_type=type(exc).__name__,execution_effect="none_confirmed")
    return report


def publish(directory, report, *, clock=time.time):
    """Atomically publish only redacted health; never persist raw account data."""
    record = dict(report, updated_at=int(clock()))
    path = Path(directory) / "health.json"
    temporary = path.with_suffix(".tmp")
    raw = json.dumps(record, allow_nan=False, separators=(",", ":"))
    with temporary.open("w") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    print(raw, flush=True)


def run(transport, directory, *, interval=60, stop=None, max_cycles=None,
        runner=cycle, writer=publish):
    from btc_v2_research.demo_worker_lock import exclusive_worker
    if type(interval) is not int or not 15 <= interval <= 300:
        raise ValueError("invalid observation interval")
    stop = stop or threading.Event()
    with exclusive_worker(directory):
        count = 0
        while not stop.is_set():
            writer(directory, runner(transport))
            count += 1
            if max_cycles is not None and count >= max_cycles:
                break
            stop.wait(interval)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--credentials", type=Path, required=True)
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--account-evidence", type=Path)
    parser.add_argument("--live-intelligence", action="store_true")
    parser.add_argument("--monitor-directory", type=Path)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--risk-policy",choices=("v31","v32-provisional"),default="v31",
                        help="Select runtime composition only; does not authorize orders")
    args = parser.parse_args()
    if args.risk_policy=="v32-provisional" and not args.account_evidence:
        parser.error("V3.2 requires independent BTC account evidence")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    key, secret = credentials(args.credentials)
    evidence = json.loads(args.account_evidence.read_text()) if args.account_evidence else None
    from btc_v2_research.demo_engine import Engine
    from btc_v2_research.demo_recovery_journal import RecoveryJournal
    from btc_v2_research.demo_intelligence import Intelligence,stream
    from btc_v2_research.admin_monitor import sanitized,SERVICE
    import asyncio
    intelligence=Intelligence() if args.live_intelligence else None
    if intelligence is not None:
        threading.Thread(target=lambda:asyncio.run(stream(intelligence,stop)),daemon=True).start()
    transport=DemoTransport(key,secret)
    journal=RecoveryJournal(args.directory,evidence["btc_id"]) if evidence else None
    engine=Engine(journal=journal,transport=transport,evidence=evidence,key=key,secret=secret) if journal else None
    if engine is not None:
        from btc_v2_research.demo_activation import AuthorizationProvider,AuthorizedSender
        from btc_v2_research.demo_broker_journal import BrokerJournal
        revision=json.loads((Path(__file__).resolve().parent.parent/"revision.json").read_text())["commit"]
        if args.risk_policy=="v32-provisional":
            from btc_v2_research.loss_runtime_composition import configure
            configure(engine,revision=revision,transport=transport,evidence=evidence)
        else:
            provider=AuthorizationProvider(revision=revision,account=evidence["btc_id"])
            engine.activation_provider=provider
            engine.authorize=provider
            engine.sender=AuthorizedSender(provider)
            engine.broker_history=BrokerJournal(journal,transport,evidence,identity_authorization=provider)
    # Absent/invalid grant disables both authorization and actual HTTP boundary.
    def writer(directory,report):
        publish(directory,report)
        if args.monitor_directory:
            events=journal.qa_recent() if journal else []
            doc=dict(service=SERVICE,updated_at=int(time.time()),health=sanitized(report),events=sanitized(events))
            path=args.monitor_directory/"report.json";temporary=path.with_suffix(".tmp")
            with temporary.open("w") as stream:
                json.dump(doc,stream,allow_nan=False);stream.flush();os.fsync(stream.fileno())
            os.chmod(temporary,0o640);os.replace(temporary,path)
    try:
        run(transport,args.directory,interval=args.interval,stop=stop,
            max_cycles=1 if args.once else None,
            runner=lambda transport:cycle(transport,evidence=evidence,intelligence=intelligence,engine=engine),writer=writer)
    finally:
        stop.set()
        if journal:journal.close()


if __name__ == "__main__":
    main()
