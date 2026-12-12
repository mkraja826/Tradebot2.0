"""Offline entry-policy projection; never calls a broker or controller."""
from copy import deepcopy

RETAINED = frozenset(("mark_trend_pullback", "mark_swing_continuation", "mark_structure_breakout"))
NEW = frozenset(("mark_volatility_expansion", "mark_vwap_mean_reversion", "mark_opening_range_breakout"))
EXCLUDED = frozenset(("mark_breakout_retest", "mark_range_rejection", "mark_rsi_reversal"))


def preview(report, policy, score):
    """Project reviewed retained candidates into the unchanged V2.1 scorer.

    New families can be observed in shadow only. This is not dispatch authority.
    Reporting data is deliberately not part of this function's interface.
    """
    def invalid(reason):
        return dict(status=reason, execution_effect="none", score=None, shadow=[])

    if not isinstance(policy, dict) or policy.get("version") != "gold-v22-policy.1":
        return invalid("invalid_policy")
    rev, modes = policy.get("revision"), policy.get("modes")
    if (type(rev) is not int or rev < 0 or not isinstance(modes, dict)
            or set(modes) != RETAINED | NEW
            or any(v not in ("enabled", "shadow", "paused") for v in modes.values())
            or any(modes[k] == "enabled" for k in NEW)):
        return invalid("invalid_policy")
    if (not isinstance(report, dict) or report.get("symbol") != "XAUTUSD"
            or report.get("status") != "observed" or report.get("entry_policy") != "gold-v21-entry.1"
            or not isinstance(report.get("candidates"), list)):
        return invalid("invalid_report")
    active, shadow = [], []
    for row in report["candidates"]:
        if not isinstance(row, dict) or not isinstance(row.get("family"), str):
            return invalid("invalid_candidate")
        family = row["family"]
        if family not in RETAINED | NEW | EXCLUDED or row.get("direction") not in ("LONG", "SHORT"):
            return invalid("invalid_candidate")
        if family in EXCLUDED or modes[family] == "paused":
            continue
        if modes[family] == "shadow":
            shadow.append(deepcopy(row))
        elif family in RETAINED:
            active.append(deepcopy(row))
    projected = deepcopy(report)
    projected["candidates"] = active
    projected.pop("entry_scoring", None)
    projected["conflicting_directions"] = len({r["direction"] for r in active}) > 1
    return dict(status="research_only", execution_effect="none", revision=rev,
                score=score(projected), shadow=shadow)
