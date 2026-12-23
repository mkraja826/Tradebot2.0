"""Offline runtime coordination; no order submission."""

class RuntimeCoordinator:
    def __init__(self, scheduler, recovery):
        self.scheduler = scheduler
        self.recovery = recovery

    def tick(self, now):
        recovery = self.recovery.reconcile()
        decision = self.scheduler.tick(now)

        return {
            "status": "observed",
            "recovery": recovery,
            "decision": decision,
            "execution_effect": "none"
        }
