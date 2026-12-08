"""Opt-in, fixed Gold entry hypotheses. No learned weights or broker writes."""
from copy import deepcopy

VERSION = "gold-v21-entry.2"
FAMILIES = frozenset(("mark_trend_pullback", "mark_structure_breakout",
    "mark_breakout_retest", "mark_range_rejection", "mark_rsi_reversal",
    "mark_swing_continuation"))
MIN_SCORE = 40
MIN_MARGIN = 8


def score(report):
    """Execution scoring: missing or unscored macro is neutral."""
    return _score(report, macro_points=0)


def _score(report, *, macro_points):
    """Count independent families once; timeframe evidence is a separate term."""
    empty = dict(version=VERSION, eligible=False, reason="invalid_scoring_evidence",
                 selected_direction=None, allocation_fraction="0", directions={})
    if (report.get("symbol") != "XAUTUSD" or report.get("status") != "observed"
            or report.get("entry_policy") != VERSION):
        return empty
    try:
        features = report["features"]
        higher, mid = (features.get(sec, features.get(str(sec)))["direction"]
                       for sec in (3600, 900))
        if any(type(x) is not int or x not in (-1, 0, 1) for x in (higher, mid)):
            return empty
        macro = report.get("macro_context", "missing")
        if macro not in ("missing", "observed"):
            return empty
        rows = report["candidates"]
        if not isinstance(rows, list):
            return empty
        unique = set()
        for row in rows:
            if row["family"] not in FAMILIES or row["direction"] not in ("LONG", "SHORT"):
                return empty
            unique.add((row["family"], row["direction"]))
    except (KeyError, TypeError, AttributeError):
        return empty
    directions = {}
    for direction, side in (("LONG", 1), ("SHORT", -1)):
        support = sorted(f for f, d in unique if d == direction)
        opposing = sorted(f for f, d in unique if d != direction)
        components = dict(base=60 if support else 0,
            timeframe_confirmation=sum(5 if x == side else -5 if x == -side else 0
                                       for x in (higher, mid)) if support else 0,
            strategy_conflict=-12 * len(opposing) if support else 0,
            additional_confirmation=min(10, 5 * max(0, len(support)-1)),
            missing_macro=0,
            macro_confirmation=side * macro_points if support else 0)
        value = max(0, min(100, sum(components.values())))
        directions[direction] = dict(score=value, support=support, opposing=opposing,
                                    components=components)
    ordered = sorted(directions, key=lambda d: (-directions[d]["score"], d))
    best, other = ordered
    value = directions[best]["score"]
    margin = value - directions[other]["score"]
    eligible = bool(directions[best]["support"] and value >= MIN_SCORE and margin >= MIN_MARGIN)
    fraction = "0"
    if eligible:
        fraction = next(tier for threshold, tier in ((80,"0.20"),(70,"0.15"),(55,"0.10"),(40,"0.05"))
                        if value >= threshold)
    return dict(version=VERSION, eligible=eligible,
        reason="qualified" if eligible else "no_candidate" if not unique else
               "score_below_minimum" if value < MIN_SCORE else "directional_margin_below_minimum",
        selected_direction=best if eligible else None, allocation_fraction=fraction,
        minimum_score=MIN_SCORE, minimum_margin=MIN_MARGIN, margin=margin,
        macro_context=macro, directions=directions)


def selected_reference(reference):
    """Recompute rather than trust a cached score or requested allocation."""
    result = score(reference.get("mark_report", {}))
    selected = deepcopy(reference)
    selected["mark_report"]["candidates"] = [c for c in selected["mark_report"].get("candidates", [])
        if result["eligible"] and c["direction"] == result["selected_direction"]]
    selected["mark_report"]["conflicting_directions"] = False
    return selected, result


def shadow_score(report, refs):
    """Compare directional daily macro evidence offline; never used by the planner.

    The original publication snapshots must have been captured by the decision
    cutoff. Missing or incomplete coverage contributes zero, never a penalty.
    This is not an intraday forecast or a calibrated probability.
    """
    from math import isfinite
    from tradebot.gold_macro_v3 import features
    cutoff = report.get("as_of")
    values = {}
    if type(cutoff) in (int, float) and isfinite(cutoff) and isinstance(refs, dict):
        try:
            values = features(refs, observed_at=cutoff)
        except (ValueError, TypeError, KeyError, OverflowError, OSError):
            values = {}
    def vote(value, threshold):
        if type(value) not in (int, float) or not isfinite(value):
            return None
        return -1 if value > threshold else 1 if value < -threshold else 0
    votes = {"broad_dollar": vote(values.get("broad_dollar_5obs_pct"), 0.2),
             "real_yield": vote(values.get("real_yield_5obs_bp"), 5)}
    observed = all(v is not None for v in votes.values())
    points = 5 * sum(votes.values()) if observed else 0
    return dict(execution_effect="none", shadow_only=True,
                macro_status="observed" if observed else "missing",
                macro_votes=votes, macro_points_long=points,
                neutral_scoring=score(report), shadow_scoring=_score(report, macro_points=points))
