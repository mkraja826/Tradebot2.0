from .heartbeat import Heartbeat
from .autonomous_runtime import AutonomousRuntime
from .gold_runtime_gate import EntryGate
from .demo_execution import DemoExecution
from .runtime_lock import exclusive_runtime
"""Standalone Gold EMA demo runtime."""
import os,signal,logging
from .runtime_config import RuntimeConfig
from .runtime import Runtime
from .dual_fib_scanner import DualFibScanner
from .v42_exit import EmergencyExit
from .scheduler import Scheduler
from .execution_ledger import ExecutionLedger
from .demo_reader import DemoReader
from .exchange import GoldMarket

def main():
    with exclusive_runtime(os.environ["GOLD_LEDGER_PATH"] + ".lock"):
        run_locked()

def run_locked():
    from recover_trading.broker import DeltaDemo
    from tradebot.delta import DeltaDemo as MarketClient
    config=RuntimeConfig(account_id=os.environ["GOLD_DEMO_ACCOUNT_ID"],
        product_id=int(os.environ["GOLD_DEMO_PRODUCT_ID"]))
    broker=DeltaDemo(os.environ["GOLD_DEMO_API_KEY"],os.environ["GOLD_DEMO_API_SECRET"])
    reader=DemoReader(broker,account_id=config.account_id,product_id=config.product_id)
    market=GoldMarket(MarketClient(allow_orders=False))
    ledger=ExecutionLedger(os.environ["GOLD_LEDGER_PATH"])
    scheduler=Scheduler(
        DualFibScanner(config,market,reader,ledger),
        config.execution_frame
    )
    commit = os.environ.get("GOLD_RELEASE_COMMIT")
    manifest = os.environ.get("GOLD_RELEASE_MANIFEST")

    if bool(commit) != bool(manifest):
        raise ValueError("Incomplete release identity")

    enabled = os.environ.get("GOLD_EXECUTION_ENABLED", "0") == "1"

    if enabled and not commit:
        raise ValueError("Standalone execution identity required")

    gate = EntryGate(
        commit, manifest,
        root="/var/lib/recover-gold-clean-control"
    ) if commit else None

    execution = DemoExecution(reader, ledger)
    coordinator=AutonomousRuntime(
        scheduler,
        execution,
        position_check=lambda: execution.check_fib_position(config),
        config,
        submission_enabled=enabled,
        entry_gate=gate,
        emergency_exit=EmergencyExit(reader,ledger,config)
    )
    coordinator.prepare_startup()
    runtime=Runtime(coordinator, heartbeat=Heartbeat(
        os.environ.get('GOLD_HEARTBEAT_PATH',
        '/var/lib/recover-gold-clean/ema_status.json')))
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:runtime.stop())
    logging.basicConfig(level=logging.INFO)
    runtime.run()

if __name__=="__main__":main()
