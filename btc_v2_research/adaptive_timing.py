"""Durable BTC demo entry pacing; never controls protective orders."""
import math

KEY="adaptive_entry_timing_v31"

def observe(journal, *, now, asof=None, decision=None, evidence=None, qualified=False, flat=True):
    if not math.isfinite(now):
        raise ValueError("invalid_clock")
    state=journal.state(KEY) or {}
    if not flat:
        state.update(awaiting_flat=True, candidate=None)
    elif state.get("awaiting_flat"):
        state.update(awaiting_flat=False, candidate=None,
                     cooldown_until=now+state.get("cooldown_seconds",120))
    remaining=max(0,state.get("cooldown_until",0)-now)
    confirmed=False
    immediate=False
    previous=state.get("candidate")
    prior=None if previous is None else dict(previous)
    reason="position_open" if not flat else "cooldown_active" if remaining else "prerequisites_failed"
    elapsed=None
    if qualified and flat and not remaining:
        if not isinstance(asof,(float,int)) or not math.isfinite(asof) or not 0<=now-asof<=90:
            raise ValueError("invalid_observation_time")
        key=[decision["side"],decision["strategy"]]
        previous=state.get("candidate")
        reason="first_observation"
        immediate=(decision["strategy"]=="breakout_retest" and evidence["strength"]>=70
                   and evidence["margin"]>=18 and evidence["coverage"]>=80)
        if previous and previous["key"]==key:
            elapsed=asof-previous["asof"]
            if 15<=elapsed<=120:
                confirmed=True
                reason="second_observation"
            elif elapsed<0 or elapsed>120:
                reason="observation_reversed" if elapsed<0 else "observation_gap"
                previous=None
            else:
                reason="duplicate_or_too_soon"
        else:
            if previous:reason="candidate_changed"
            previous=None
        if not previous or confirmed:
            state["candidate"]=dict(key=key,asof=asof)
        confirmed=confirmed or immediate
        if immediate:reason="strong_breakout_immediate"
    else:
        state["candidate"]=None
    journal.save_state(KEY,state)
    return dict(confirmation=confirmed,cooldown=remaining==0,
                cooldown_remaining=remaining,immediate_confirmation=immediate,
                confirmation_evaluated=bool(qualified and flat and not remaining),
                confirmation_reason=reason,observation_asof=asof,
                prior_candidate=prior,candidate=state.get("candidate"),
                observation_elapsed=elapsed)

def record_attempt(journal, *, strength):
    # Called before transmission. A crash or ambiguous send conservatively
    # starts cooldown only after authenticated flat recovery.
    state=journal.state(KEY) or {}
    state.update(awaiting_flat=True,candidate=None,
                 cooldown_seconds=60 if strength>=70 else 120 if strength>=50 else 180)
    journal.save_state(KEY,state)
