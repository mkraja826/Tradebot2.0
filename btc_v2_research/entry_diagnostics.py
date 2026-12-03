"""Explain the existing entry gates without changing execution eligibility."""


def explain(conditions, decision, sizing, pacing):
    if decision.get("side") not in (-1, 1):
        sizing_reason = "not_evaluated_no_selected_strategy"
    elif sizing is None:
        sizing_reason = "allocation_tier_unavailable"
    elif sizing.get("entry_sizing_verified") is not True:
        sizing_reason = "sizing_unverified_or_zero_quantity"
    else:
        sizing_reason = "verified"
    checks = {}
    for name, passed in conditions.items():
        evaluated = not (name == "capital" and decision.get("side") not in (-1, 1))
        if name == "confirmation":
            evaluated = pacing["confirmation_evaluated"]
        checks[name] = dict(status="not_evaluated" if not evaluated else "passed" if passed is True else "failed")
    return dict(checks=checks, sizing_reason=sizing_reason,
                first_failed_gate=next((k for k, v in checks.items() if v["status"] == "failed"), None),
                confirmation={k: pacing[k] for k in (
                    "confirmation_evaluated", "confirmation_reason", "observation_asof",
                    "prior_candidate", "candidate", "observation_elapsed")})
