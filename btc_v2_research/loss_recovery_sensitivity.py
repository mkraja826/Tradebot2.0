"""Outcome-only recovery ladder sensitivity; never a strategy backtest.

Assume every historical loss is significant, every win is market-qualified,
unchanged entries and exits, proportional P&L/costs, and original baseline
quantities. Missing funding, actual initial risk and stop paths prevent
verified policy replay. No broker access or persistent state writes.
"""
from decimal import Decimal, ROUND_FLOOR
from btc_v2_research.loss_recovery_intelligence import MULTIPLIERS, finite


def compare(trades):
    level = wins = 0
    baseline = adjusted = peak0 = peak1 = drawdown0 = drawdown1 = Decimal(0)
    results = []
    previous_close = None
    for trade in trades:
        opened, closed = trade["opened"], trade["closed"]
        if not opened < closed or previous_close is not None and opened < previous_close:
            raise ValueError("overlapping or unordered episodes")
        previous_close = closed
        q = trade["quantity"]
        pnl = finite(trade["net_before_funding"])
        if type(q) is not int or q <= 0:
            raise ValueError("invalid quantity")
        m = MULTIPLIERS[level]
        size = int((q * m).to_integral_value(rounding=ROUND_FLOOR))
        simulated = pnl * size / q
        baseline += pnl
        adjusted += simulated
        peak0, peak1 = max(peak0, baseline), max(peak1, adjusted)
        drawdown0, drawdown1 = max(drawdown0, peak0-baseline), max(drawdown1, peak1-adjusted)
        results.append(dict(quantity=q, scenario_quantity=size, multiplier=str(m),
                            net_before_funding=str(pnl), scenario_pnl=str(simulated)))
        if size:
            if simulated < 0:
                level = min(3,level+1)
                wins = 0
            elif simulated > 0 and level:
                wins += 1
                if wins >= 2:
                    level -= 1
                    wins = 0
            else:
                wins = 0
    return dict(status="outcome_only_sensitivity", count=len(results),
                baseline_pnl=str(baseline), scenario_pnl=str(adjusted),
                baseline_closed_pnl_drawdown=str(drawdown0),
                scenario_closed_pnl_drawdown=str(drawdown1),
                trades=results, execution_effect="none",
                limitations=["All losses assumed significant; all wins assumed market-qualified",
                             "Unchanged entry and exit prices, baseline size and proportional costs",
                             "Funding, equity path, actual initial risk, intratrade data and stop logic not replayed"])
