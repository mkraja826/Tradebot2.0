"""Pure BTC V3.2 early-loss overlay; no broker I/O or order authority.

The existing adaptive trailing/TP planner remains authoritative. A future
adapter must verify position ownership, exchange protection and fresh market
data, persist state, and route any proposal through the existing executor.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_CEILING


def positive(value):
    try:
        v = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("invalid numeric observation") from None
    if not v.is_finite() or v <= 0:
        raise ValueError("invalid numeric observation")
    return v


@dataclass(frozen=True)
class StopState:
    position_id: str
    last_asof: int = -1
    adverse_count: int = 0


@dataclass(frozen=True)
class StopProposal:
    state: StopState
    action: str
    reason: str
    stop: Decimal | None = None


def evaluate_stop(*, state, position_id, side, entry, mark, stop, atr, tick,
                  now, asof, structure_invalidated, trend_opposed,
                  flow_opposed, protection_verified, structure_stop=None,
                  max_age=90, confirmation_count=2, max_gap=120):
    """Require distinct fresh confirmations of adverse structure + trend/flow.

    Missing evidence cannot initiate an exit or amend; the exchange stop stays.
    Candidate stop must be tick-aligned and strictly reduce risk. The mark and
    stop are observations, not guaranteed fill prices.
    """
    if side not in (-1, 1) or not position_id:
        raise ValueError("invalid position identity or side")
    if (type(max_age) is not int or max_age <= 0 or
            type(confirmation_count) is not int or confirmation_count < 2 or
            type(max_gap) is not int or max_gap <= 0):
        raise ValueError("invalid confirmation policy")
    if state is None or state.position_id != position_id:
        state = StopState(position_id)
    if protection_verified is not True:
        return StopProposal(StopState(position_id, state.last_asof), "hold", "protection_unverified")
    if (type(now) is not int or type(asof) is not int or
            not 0 <= now - asof <= max_age):
        return StopProposal(StopState(position_id, state.last_asof), "hold", "stale_observation")
    if asof <= state.last_asof:
        return StopProposal(state, "hold", "duplicate_or_out_of_order_observation")
    try:
        e, m, old, a, t = map(positive, (entry, mark, stop, atr, tick))
        if old % t:
            raise ValueError("invalid stop tick")
    except ValueError:
        return StopProposal(StopState(position_id, asof), "hold", "invalid_price_evidence")
    if side * (m - old) <= 0:
        return StopProposal(StopState(position_id, asof), "hold", "exchange_stop_crossed")
    if (type(structure_invalidated) is not bool or
            type(trend_opposed) is not bool or type(flow_opposed) is not bool):
        return StopProposal(StopState(position_id, asof), "hold", "missing_signal_evidence")
    adverse = side * (m - e) < 0 and structure_invalidated and (trend_opposed or flow_opposed)
    prior = state.adverse_count if 0 < asof - state.last_asof <= max_gap else 0
    next_state = StopState(position_id, asof, prior + 1 if adverse else 0)
    if not adverse:
        return StopProposal(next_state, "hold", "no_confirmed_loss_invalidation")
    if next_state.adverse_count >= confirmation_count:
        return StopProposal(next_state, "exit", "confirmed_loss_invalidation")
    if structure_stop is not None:
        try:
            level = positive(structure_stop)
            raw = level - side * a * Decimal("0.25")
            candidate = (raw / t).to_integral_value(
                rounding=ROUND_FLOOR if side == 1 else ROUND_CEILING) * t
            if candidate > 0 and side * (candidate - old) > 0 and side * (m - candidate) > 0:
                return StopProposal(next_state, "tighten", "adverse_structure", candidate)
        except ValueError:
            pass
    return StopProposal(next_state, "hold", "awaiting_confirmation")
