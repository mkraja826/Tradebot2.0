"""Bounded, observational lifecycle metrics. Never a trading decision input."""
from collections import Counter
from math import isfinite

def elapsed(start,end):
    if any(type(x) not in (int,float) or not isfinite(x) for x in (start,end)):
        return None
    return round(end-start,6) if end>=start else None

def closure_latency(row):
    """Only actual exchange exit evidence can establish exchange-to-recognition lag."""
    return elapsed(row.get("exchange_exit_at"),row.get("closed_observed_at"))

class LifecycleMetrics:
    def __init__(self):
        self.closure_at=None
        self.reentry_seconds=None
        self.reasons=Counter()
        self.cycles=0
    def observe(self,event,*,started,finished,evaluation_end=None):
        self.cycles+=1
        status=event.get("status")
        if event.get("lifecycle") in ("closed","flat_attribution_unverified","terminal_no_fill"):
            self.closure_at=finished
            self.reentry_seconds=None
        evaluated=event.get("family_evaluations")
        if evaluated is not None and self.closure_at is not None:
            self.reentry_seconds=elapsed(self.closure_at,finished if evaluation_end is None else evaluation_end)
            self.closure_at=None
        if evaluated is not None and status not in ("acknowledged","unknown","entry_preview"):
            # Fixed bounded labels; never retain arbitrary error payloads.
            label=status if status in ("duplicate_signal","stale_signal","boundary_already_used","no_enabled_opportunity","entry_scanning_paused","protected_entry_paused","current_exposure_not_flat","quote_read_retry","entry_features_unconfirmed","mark_bracket_mismatch","owned_or_unresolved","stale_entry_observation","observation_retry","reduced_budget_below_one_contract","missing_recovery_identity","entry_dispatch_incompatible","mode_not_enabled") else "other"
            self.reasons[label]+=1
        return dict(cycle_seconds=elapsed(started,finished),reentry_evaluation_seconds=self.reentry_seconds,
                    reentry_pending=self.closure_at is not None,cycles=self.cycles,rejection_counts=dict(self.reasons),
                    submission=event.get("submission_timing"))

def historical_closure_metrics(journal,*,limit=100):
    from contextlib import closing
    from .shadow_trading import loads
    if type(limit) is not int or not 1<=limit<=1000:raise ValueError("invalid_metric_limit")
    with closing(journal.connect(True)) as db:
        journal.state(db)
        rows=[loads(raw) for (raw,) in db.execute("SELECT payload FROM closed ORDER BY rowid DESC LIMIT ?",(limit,))]
    samples=[dict(entry_id=r.get("entry_id"),closure_recognition_seconds=closure_latency(r)) for r in rows if r.get("status") in ("closed","flat_attribution_unverified")]
    known=[r["closure_recognition_seconds"] for r in samples if r["closure_recognition_seconds"] is not None]
    return dict(samples=samples,known=len(known),unknown=len(samples)-len(known),
                average_seconds=round(sum(known)/len(known),6) if known else None)
