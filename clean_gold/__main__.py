from .heartbeat import Heartbeat
from .autonomous_runtime import AutonomousRuntime
from .gold_runtime_gate import EntryGate
from .demo_execution import DemoExecution
from .runtime_lock import exclusive_runtime
"""Standalone Gold EMA demo runtime."""
import os,signal,logging
from .runtime_config import RuntimeConfig
from .runtime import Runtime
from .v43 import V43Scanner, V43Scheduler
from .v43_protection import BreakEvenManager
from .production_market import ProductionGoldMarket
from .v42_exit import EmergencyExit
from .execution_ledger import ExecutionLedger
from .demo_reader import DemoReader

def main():
    with exclusive_runtime(os.environ["GOLD_LEDGER_PATH"] + ".lock"):
        run_locked()

def run_locked():
    from recover_trading.broker import DeltaDemo
    config=RuntimeConfig(account_id=os.environ["GOLD_DEMO_ACCOUNT_ID"],
        product_id=int(os.environ["GOLD_DEMO_PRODUCT_ID"]),execution_frame="5m",
        risk_fraction="0.05",atr_multiplier="1")
    broker=DeltaDemo(os.environ["GOLD_DEMO_API_KEY"],os.environ["GOLD_DEMO_API_SECRET"])
    reader=DemoReader(broker,account_id=config.account_id,product_id=config.product_id)
    market=ProductionGoldMarket()
    ledger=ExecutionLedger(os.environ["GOLD_LEDGER_PATH"])
    scheduler=V43Scheduler(
        V43Scanner(config,market,reader,ledger),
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

    coordinator=AutonomousRuntime(
        scheduler,
        DemoExecution(reader,ledger),
        config,
        submission_enabled=enabled,
        entry_gate=gate,
        emergency_exit=EmergencyExit(reader,ledger,config),
        position_manager=BreakEvenManager(reader,ledger,config,market)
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
