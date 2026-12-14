"""Research-only Trend Pullback policy with strategy-owned lifecycle.

All thresholds are hypotheses, not calibrated settings. No order submission,
position mutations, exchange access or runtime registration.
"""
from dataclasses import dataclass
from math import floor
from .contracts import (Decision, EntryPlan, Position, MarketUpdate, FAMILY,
                        VERSION, finite, tick_floor, tick_ceil)

@dataclass(frozen=True)
class PullbackSetup:
    side: int
    entry: float
    atr: float
    hourly_ema20: float
    hourly_ema50: float
    mid_direction: int
    adx15: float
    ema9: float
    ema21: float
    prior_close: float
    prior_ema9: float
    last_open: float
    last_close: float
    pullback_extreme: float
    structural_target: float
    setup_id: str
    failed_setup_id: str | None = None

@dataclass(frozen=True)
class Policy:
    swing_buffer_atr: float = .4
    min_adx: float = 20.
    min_net_reward_risk: float = 1.5
    breakeven_r: float = 1.
    extension_trigger: float = .7
    max_extensions: int = 2
    stall_bars: int = 8
    stall_progress_r: float = .25

def plan(setup: PullbackSetup, *, tick: float, contract_units: float,
         risk_budget_usd: float, max_contracts: int, costs_per_unit: float,
         policy: Policy = Policy()) -> EntryPlan | None:
    """Build a hypothetical plan from completed-bar evidence and explicit cost/risk inputs."""
    s = setup.side
    vals = (setup.entry, setup.atr, setup.hourly_ema20, setup.hourly_ema50,
            setup.adx15, setup.ema9, setup.ema21, setup.prior_close,
            setup.prior_ema9, setup.last_open, setup.last_close,
            setup.pullback_extreme, setup.structural_target,
            tick, contract_units, risk_budget_usd, costs_per_unit,
            policy.swing_buffer_atr, policy.min_adx, policy.min_net_reward_risk)
    if (s not in (1, -1) or isinstance(s,bool) or not finite(*vals) or
        min(vals[:14]) <= 0 or tick <= 0 or contract_units <= 0 or
        risk_budget_usd <= 0 or costs_per_unit < 0 or
        type(max_contracts) is not int or max_contracts < 1 or
        policy.swing_buffer_atr < 0 or policy.min_net_reward_risk <= 0 or
        not setup.setup_id or setup.setup_id == setup.failed_setup_id):
        return None
    if not (s * (setup.hourly_ema20 - setup.hourly_ema50) > 0 and
            setup.mid_direction == s and setup.adx15 >= policy.min_adx and
            s * (setup.ema9 - setup.ema21) > 0 and
            s * (setup.prior_close - setup.prior_ema9) <= 0 and
            s * (setup.last_close - setup.ema9) > 0 and
            s * (setup.last_close - setup.last_open) > 0):
        return None
    if s * (setup.entry - setup.pullback_extreme) <= 0:
        return None
    raw_stop = setup.pullback_extreme - s * policy.swing_buffer_atr * setup.atr
    stop = (tick_floor if s == 1 else tick_ceil)(raw_stop, tick)
    target = (tick_floor if s == 1 else tick_ceil)(setup.structural_target, tick)
    loss = s * (setup.entry - stop) + costs_per_unit
    reward = s * (target - setup.entry) - costs_per_unit
    if (min(stop, target) <= 0 or s * (setup.entry - stop) <= 0 or
        loss <= 0 or reward <= 0 or reward / loss < policy.min_net_reward_risk):
        return None
    unit_risk = loss * contract_units
    quantity = min(max_contracts, floor(risk_budget_usd / unit_risk))
    if quantity < 1:
        return None
    return EntryPlan(FAMILY, VERSION, s, setup.entry, stop, target, setup.atr,
                     quantity, quantity * unit_risk,
                     quantity * contract_units * reward, costs_per_unit)

def manage(position: Position, market: MarketUpdate, *, tick: float,
           policy: Policy = Policy()) -> Decision:
    """Evaluate only the originating strategy. Return one advisory action."""
    p = position.plan
    s = p.side
    hold = lambda reason: Decision("maintain", reason)
    if p.family != FAMILY or p.version != VERSION or s not in (1,-1):
        return hold("strategy_ownership_mismatch")
    if (not finite(position.fill, position.current_stop, position.current_target,
                   market.mark, market.close, market.atr, market.best_completed_close,
                   tick, p.stop, p.target, p.costs_per_unit,
                   policy.breakeven_r, policy.extension_trigger,
                   policy.stall_progress_r) or
        min(position.fill, position.current_stop, position.current_target,
            market.mark, market.close, market.atr, tick) <= 0 or
        type(market.completed_bars) is not int or market.completed_bars < 1 or
        type(position.extensions) is not int or position.extensions < 0):
        return hold("invalid_or_incomplete_evidence")
    if s * (position.current_stop - p.stop) < -1e-8:
        return hold("existing_stop_loosened_review")
    if not (s * (market.mark - position.current_stop) > 0 and
            s * (position.current_target - market.mark) > 0):
        return hold("existing_bracket_crossed_reconcile")
    risk = s * (position.fill - p.stop)
    if risk <= 0:
        return hold("invalid_fill_risk")
    progress = s * (market.close - position.fill)
    best = max(0., s * (market.best_completed_close - position.fill))
    if market.structure_invalidated:
        return Decision("close", "trend_structure_invalidated")
    if not market.trend_aligned and progress <= 0:
        return Decision("close", "trend_alignment_lost_without_progress")
    if market.completed_bars >= policy.stall_bars and best < policy.stall_progress_r * risk:
        return Decision("close", "pullback_time_exit_no_followthrough")
    # Candidate stops are monotonic and must remain on the protective side of the mark.
    levels = []
    swing = market.confirmed_trailing_swing
    if market.trend_aligned and swing is not None and finite(swing) and swing > 0 and best >= .5*risk:
        levels.append(swing - s * policy.swing_buffer_atr * market.atr)
    # Break-even uses caller-supplied actual/estimated round-trip costs per unit,
    # or the initial planning estimate if updated costs are absent.
    costs = p.costs_per_unit if market.costs_per_unit is None else market.costs_per_unit
    # Structural stops retain their outward buffer; cost break-even rounds
    # toward profit to avoid leaving a fractional tick of modeled costs unpaid.
    round_stop = tick_floor if s == 1 else tick_ceil
    levels = [round_stop(v,tick) for v in levels]
    if finite(costs) and costs >= 0 and best >= policy.breakeven_r * risk:
        round_cost_stop = tick_ceil if s == 1 else tick_floor
        levels.append(round_cost_stop(position.fill + s * costs,tick))
    valid = [v for v in levels if v > 0 and
             s*(v-position.current_stop) >= tick - 1e-8 and
             s*(market.mark-v) >= tick - 1e-8 and
             s*(market.close-v) >= tick - 1e-8 and
             s*(position.current_target-v) >= tick - 1e-8]
    if valid:
        return Decision("update_stop", "structural_or_cost_aware_stop", stop=max(valid,key=lambda v:s*v))
    # Only extend toward a newly confirmed structural level, with risk protected.
    nxt = market.next_structural_target
    target_distance = s * (position.current_target - position.fill)
    if (market.trend_aligned and market.momentum_confirmed and
        position.extensions < policy.max_extensions and
        finite(costs) and costs >= 0 and
        s*(position.current_stop-position.fill) >= costs - 1e-8 and
        target_distance > 0 and progress >= policy.extension_trigger*target_distance and
        nxt is not None and finite(nxt) and nxt > 0):
        target = (tick_floor if s==1 else tick_ceil)(nxt,tick)
        if s*(target-position.current_target) >= tick - 1e-8 and s*(target-market.mark) >= tick - 1e-8:
            return Decision("update_target", "confirmed_next_structure", target=target)
    return hold("no_new_pullback_management_action")
