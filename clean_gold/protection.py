"""Offline fixed bracket verification."""

from decimal import Decimal


def verify_protection(side, fill, stop, target, tick, *, strategy=None):
    if side not in ("buy", "sell"):
        raise ValueError("Invalid side")

    p, sl, tp, t = map(
        lambda x: Decimal(str(x)),
        (fill, stop, target, tick)
    )

    if any(not x.is_finite() or x <= 0
           for x in (p, sl, tp, t)):
        raise ValueError("Invalid price")

    sign = 1 if side == "buy" else -1
    risk = sign * (p - sl)
    reward = sign * (tp - p)

    multiple = 10 if strategy in ("fib_1h", "fib_1h_15m") else 3
    valid = (
        risk > 0
        and reward > 0
        and sl % t == 0
        and tp % t == 0
        and abs(reward - multiple * risk) <= t
    )

    return {
        "valid": valid,
        "risk_distance": str(risk),
        "reward_distance": str(reward),
        "reward_risk": str(reward / risk)
        if risk > 0 else None,
    }
