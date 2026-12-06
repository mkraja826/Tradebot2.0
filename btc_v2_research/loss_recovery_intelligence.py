"""Pure BTC V3.2 loss-recovery sizing overlay, not an execution controller.

Consume only reconciled, fully closed BTC demo episodes in durable order.
No leverage changes, martingale, balance transfers or forced minimum size.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR

MULTIPLIERS = tuple(map(Decimal, ("1", "0.75", "0.50", "0.25")))


def finite(value):
    try:
        v = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("invalid monetary input") from None
    if not v.is_finite():
        raise ValueError("invalid monetary input")
    return v


@dataclass(frozen=True)
class RecoveryState:
    account_id: str
    last_sequence: int = 0
    loss_level: int = 0
    consecutive_wins: int = 0

    @property
    def multiplier(self):
        return MULTIPLIERS[self.loss_level]


def apply_close(state, *, account_id, symbol, sequence, net_pnl, initial_risk_usd,
                reconciled, fully_closed, market_recovered,
                significant_fraction="0.5", wins_to_recover=2):
    """Apply a verified full close exactly once; return state and audit reason.

    Sequence is a contiguous account-scoped closure journal index, NOT a fill ID.
    Net P&L must include fees and funding from verified settlement.
    """
    if (not state.account_id or account_id != state.account_id or symbol != "BTCUSD"
            or reconciled is not True or fully_closed is not True):
        return state, "unverified_or_wrong_scope"
    if type(sequence) is not int or sequence <= 0:
        return state, "invalid_sequence"
    if sequence <= state.last_sequence:
        return state, "duplicate_or_old_close"
    if sequence != state.last_sequence + 1:
        return state, "closure_gap_requires_reconciliation"
    fraction = finite(significant_fraction)
    if not 0 < fraction <= 1 or type(wins_to_recover) is not int or wins_to_recover < 2:
        raise ValueError("invalid recovery policy")
    if not 0 <= state.loss_level < len(MULTIPLIERS) or state.consecutive_wins < 0:
        raise ValueError("invalid recovery state")
    try:
        pnl, risk = finite(net_pnl), finite(initial_risk_usd)
        if risk <= 0:
            raise ValueError("unverified initial risk")
    except ValueError:
        return state, "missing_risk_or_pnl"
    level, wins = state.loss_level, state.consecutive_wins
    reason = "unchanged"
    if pnl < 0:
        if -pnl >= risk * fraction or level > 0:
            level = min(level + 1, len(MULTIPLIERS) - 1)
            reason = "reduce_risk_after_loss"
        wins = 0
    elif pnl > 0 and market_recovered is True and level > 0:
        wins += 1
        if wins >= wins_to_recover:
            level -= 1
            wins = 0
            reason = "gradual_risk_restoration"
        else:
            reason = "recovery_win_recorded"
    else:
        wins = 0
    return RecoveryState(state.account_id, sequence, level, wins), reason


def recovery_size(*, state, baseline_quantity, risk_per_contract_usd,
                  baseline_risk_budget_usd):
    """Cap quantity by a reduced monetary risk budget, never raise baseline.

    Risk per contract includes stop distance, fees and configured slippage.
    An insufficient budget yields zero contracts, not a forced one-contract entry.
    """
    if type(baseline_quantity) is not int or baseline_quantity < 0:
        raise ValueError("invalid baseline quantity")
    cost, budget = finite(risk_per_contract_usd), finite(baseline_risk_budget_usd)
    if cost <= 0 or budget < 0 or not 0 <= state.loss_level < len(MULTIPLIERS):
        raise ValueError("invalid risk budget or state")
    capped = min(budget, cost * baseline_quantity) * state.multiplier
    quantity = min(baseline_quantity, int((capped / cost).to_integral_value(rounding=ROUND_FLOOR)))
    return {"quantity": quantity, "risk_multiplier": str(state.multiplier),
            "risk_budget_usd": str(capped), "estimated_risk_usd": str(cost * quantity)}
