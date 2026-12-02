"""BTC V3.1 shadow-only adaptive scoring. No order or broker integration."""
from decimal import Decimal
from btc_v2_research.weighted_entry import score

def evaluate(features):
    """Reuse baseline feature validation; retain raw and normalized evidence."""
    baseline = score(features)
    coverage = baseline["coverage"]
    bull = baseline["bullish"] * 100 / coverage if coverage else 0.0
    bear = baseline["bearish"] * 100 / coverage if coverage else 0.0
    strength, margin = max(bull, bear), abs(bull-bear)
    checks = dict(coverage=coverage >= 60, score=strength >= 40,
                  score_margin=margin >= 8 and bull != bear)
    side = (1 if bull > bear else -1) if all(checks.values()) else 0
    allocation = Decimal("0")
    if side:
        allocation = (Decimal("0.20") if strength >= 70 else
                      Decimal("0.15") if strength >= 60 else
                      Decimal("0.10") if strength >= 50 else Decimal("0.05"))
        # Missing evidence limits exposure independently of normalized score.
        cap = Decimal("0.05") if coverage < 70 else Decimal("0.10") if coverage < 80 else Decimal("0.20")
        allocation = min(allocation, cap)
    return dict(side=side, raw_bullish=baseline["bullish"],
                raw_bearish=baseline["bearish"], bullish=bull, bearish=bear,
                coverage=coverage, margin=margin, strength=strength,
                allocation=str(allocation), conditions=checks,
                feature_details=baseline["details"], execution_eligible=False,
                reason="shadow_candidate" if side else "insufficient_evidence")

def select_shadow(context, evidence):
    """Route observed strategy candidates only; never invent a setup."""
    regime = context.get("regime", {})
    trend, volatility = regime.get("trend"), regime.get("volatility")
    allowed = {
        "bullish": ("continuation", "ema_pullback", "breakout_retest", "sweep_reversal", "flow_momentum"),
        "bearish": ("continuation", "ema_pullback", "breakout_retest", "sweep_reversal", "flow_momentum"),
        "range_or_weak": ("range_reversion", "sweep_reversal", "breakout_retest", "ema_pullback", "flow_momentum"),
    }
    side = evidence["side"]
    names = allowed.get(trend, ()) if context.get("status") == "observed" and volatility in ("low","normal","high") else ()
    if volatility == "high":
        names = tuple(n for n in names if n in ("breakout_retest","sweep_reversal","flow_momentum"))
    candidates = context.get("candidates", {})
    matches = [n for n in names if side in (-1,1) and type(candidates.get(n)) is int and candidates[n] == side]
    return dict(side=side if matches else 0, strategy=matches[0] if matches else None,
                qualifying_strategies=matches, allocation=evidence["allocation"] if matches else "0",
                reason="shadow_candidate" if matches else "no_compatible_observed_setup",
                execution_eligible=False)
