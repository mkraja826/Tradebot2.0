"""Simulation-only autonomous coordination."""

from datetime import date
from .offline_execution import OfflineExecution
from .runtime_recovery import RuntimeRecovery


class SimulatedRuntime:

    def __init__(self, scheduler, execution, snapshot):
        if type(execution) is not OfflineExecution:
            raise ValueError("Offline execution required")

        self.scheduler = scheduler
        self.execution = execution
        self.snapshot = snapshot
        self.ledger = execution.ledger
        self.recovery = RuntimeRecovery(
            self.ledger, execution
        )

    def tick(self, now):
        recovery = self.recovery.reconcile()

        if self.ledger.unresolved():
            return {
                "status": "recovery_pending",
                "recovery": recovery,
                "execution_effect": "none"
            }

        decision = self.scheduler.tick(now)

        if decision.get("status") != "planned":
            return {
                "status": "no_entry",
                "decision": decision,
                "execution_effect": "none"
            }

        day = date.fromisoformat(decision["ny_date"])

        ack = self.execution.execute(
            day,
            decision,
            self.snapshot()
        )

        return {
            "status": "simulated_execution",
            "acknowledgement": ack,
            "execution_effect": "simulation_only"
        }
