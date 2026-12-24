"""Demo runtime coordination; not activated."""

from .runtime_recovery import RuntimeRecovery

class AutonomousRuntime:
    def __init__(self, scheduler, execution, config=None, *, submission_enabled=False, entry_gate=None):
        self.submission_enabled = submission_enabled is True
        self.entry_gate = entry_gate
        self.config = config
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

        if self.config is None:
            return {
                "status": "configuration_missing",
                "decision": decision,
                "execution_effect": "none"
            }

        if decision.get("status") != "planned":
            return {
                "status": "no_entry",
                "decision": decision,
                "execution_effect": "none"
            }


        if self.submission_enabled:
            if self.entry_gate is None:
                return {
                    'status': 'entry_gate_missing',
                    'execution_effect': 'none'
                }
            with self.entry_gate.entry_window() as allowed:
                if allowed is not True:
                    return {
                        'status': 'entries_paused',
                        'execution_effect': 'none'
                    }
                from datetime import date
                ack = self.execution.submit(
                    date.fromisoformat(decision['ny_date']),
                    decision,
                    leverage=self.config.leverage,
                    lot_step=self.config.lot_step,
                    min_lots=self.config.min_lots,
                )
                return {
                    'status': 'submission_processed',
                    'execution_effect': 'demo_submission_attempt',
                    'decision': decision,
                    'acknowledgement': ack,
                }

        return {
            "status": "decision_ready",
            "decision": decision,
            "execution_effect": "none",
            "submission_ready": False
        }
