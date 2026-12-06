"""Durable account-bound V3.2 shadow state; never transmits exchange orders."""
from dataclasses import asdict
from btc_v2_research.loss_stop_intelligence import StopState, evaluate_stop
from btc_v2_research.loss_recovery_intelligence import RecoveryState, apply_close, recovery_size


class LossIntelligenceJournal:
    """Use the existing single-worker RecoveryJournal and its account binding.

    State and sequence are committed in one SQLite row. Only the engine's
    exclusive worker may write; no separate background writer is supported.
    Closure input must originate from a verified settlement adapter, which is
    intentionally not implemented by this module.
    """
    RECOVERY_KEY = "v32_loss_recovery"
    STOP_KEY = "v32_loss_stop"

    def __init__(self, journal):
        self.journal = journal

    def recovery(self):
        row = self.journal.state(self.RECOVERY_KEY)
        if row is None:
            return None
        if row.get("schema") != 1:
            raise ValueError("unknown_recovery_schema")
        state = RecoveryState(**row["state"])
        if state.account_id != self.journal.account:
            raise ValueError("recovery_account_mismatch")
        if (type(state.last_sequence) is not int or state.last_sequence < 0 or
                type(state.loss_level) is not int or not 0 <= state.loss_level <= 3 or
                type(state.consecutive_wins) is not int or state.consecutive_wins < 0):
            raise ValueError("invalid_recovery_state")
        return state

    def initialize(self, *, verified_sequence, flat_verified, settlement_checkpoint_verified):
        """Explicit bootstrap at a reconciled flat checkpoint; never auto-reset."""
        if (flat_verified is not True or settlement_checkpoint_verified is not True or
                type(verified_sequence) is not int or verified_sequence < 0):
            raise ValueError("unverified_recovery_checkpoint")
        if self.recovery() is not None:
            raise ValueError("recovery_already_initialized")
        state = RecoveryState(self.journal.account, last_sequence=verified_sequence)
        self.journal.save_state(self.RECOVERY_KEY, {"schema": 1, "state": asdict(state)})
        return state

    def record_close(self, **closure):
        state = self.recovery()
        if state is None:
            return {"status": "uninitialized", "execution_effect": "none"}
        next_state, reason = apply_close(state, **closure)
        if next_state != state:
            self.journal.save_state(self.RECOVERY_KEY, {"schema": 1, "state": asdict(next_state)})
        return {"status": reason, "risk_multiplier": str(next_state.multiplier),
                "last_sequence": next_state.last_sequence, "execution_effect": "none"}

    def size(self, **inputs):
        state = self.recovery()
        if state is None:
            return {"status": "uninitialized", "execution_effect": "none"}
        return dict(recovery_size(state=state, **inputs), status="shadow_proposal",
                    execution_effect="none")

    def clear_stop(self):
        self.journal.save_state(self.STOP_KEY, None)

    def stop(self, **inputs):
        row = self.journal.state(self.STOP_KEY)
        if row is not None and row.get("schema") != 1:
            raise ValueError("unknown_stop_schema")
        if row is not None and row.get("account") != self.journal.account:
            raise ValueError("stop_account_mismatch")
        state = StopState(**row["state"]) if row is not None else None
        proposal = evaluate_stop(state=state, **inputs)
        self.journal.save_state(self.STOP_KEY, {"schema": 1,
            "account": self.journal.account, "state": asdict(proposal.state)})
        return {"status": "shadow_proposal", "action": proposal.action,
                "reason": proposal.reason, "stop": str(proposal.stop) if proposal.stop is not None else None,
                "adverse_count": proposal.state.adverse_count, "execution_effect": "none"}
