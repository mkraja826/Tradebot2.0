"""Demo runtime coordination; not activated."""

from .runtime_recovery import RuntimeRecovery

class AutonomousRuntime:
    def __init__(self, scheduler, execution, config=None, *, submission_enabled=False, entry_gate=None, emergency_exit=None, position_manager=None):
        self.submission_enabled = submission_enabled is True
        self.entry_gate = entry_gate
        self.emergency_exit = emergency_exit
        self.position_manager = position_manager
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
        if self.emergency_exit is not None and not self.emergency_exit.reconcile():
            return {"status":"emergency_recovery_pending","execution_effect":"none"}
        recovery = self.recovery.reconcile()

        if self.ledger.unresolved():
            return {
                "status": "recovery_pending",
                "recovery": recovery,
                "execution_effect": "none"
            }

        if self.position_manager is not None:
            management = self.position_manager.tick(now,submission_enabled=self.submission_enabled,entry_gate=self.entry_gate)
            if management is not None:
                return management

        decision = self.scheduler.tick(now)

        if self.config is None:
            return {
                "status": "configuration_missing",
                "decision": decision,
                "execution_effect": "none"
            }

        if decision.get("status") == "emergency_exit_ready":
            if not self.submission_enabled or self.emergency_exit is None or self.entry_gate is None:
                return {"status":"emergency_decision_ready","decision":decision,"execution_effect":"none"}
            try:
                # Observe verifies release identity; entry pause does not block owned-position management.
                self.entry_gate.observe()
            except (OSError, ValueError, TypeError, KeyError):
                return {"status":"emergency_release_unverified","decision":decision,"execution_effect":"none"}
            return self.emergency_exit.submit(decision)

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
