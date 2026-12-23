"""Demo runtime coordination; not activated."""

from .runtime_recovery import RuntimeRecovery

class AutonomousRuntime:
    def __init__(self, scheduler, execution):
        self.scheduler = scheduler
        self.execution = execution
        self.ledger = execution.ledger
        self.recovery = RuntimeRecovery(
            self.ledger, execution
        )

    def prepare_startup(self):
        """Caller must hold exclusive runtime ownership."""
        retired = self.recovery.retire_unclaimed()

        return {
            "retired": retired,
            "execution_effect": "none"
        }

    def tick(self, now):
        recovery = self.recovery.reconcile()

        if self.ledger.unresolved():
            return {
                "status": "recovery_pending",
                "recovery": recovery,
                "execution_effect": "none"
            }

        decision = self.scheduler.tick(now)

        return {
            "status": "decision_ready",
            "decision": decision,
            "execution_effect": "none"
        }
