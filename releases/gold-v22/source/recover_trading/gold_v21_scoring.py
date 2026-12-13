"""Opt-in, fixed Gold entry hypotheses. No learned weights or broker writes."""
from copy import deepcopy

VERSION = "gold-v21-entry.1"
FAMILIES = frozenset(("mark_trend_pullback", "mark_structure_breakout",
    "mark_breakout_retest", "mark_range_rejection", "mark_rsi_reversal",
    "mark_swing_continuation", "mark_volatility_expansion",
    "mark_vwap_mean_reversion", "mark_opening_range_breakout"))
MIN_SCORE = 40
MIN_MARGIN = 8


def score(report):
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
            missing_macro=-5 if support and macro == "missing" else 0)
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
