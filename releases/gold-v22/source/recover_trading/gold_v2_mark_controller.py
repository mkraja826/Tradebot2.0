"""Explicit Gold demo mark controller, not installed or callable by the shadow worker."""
from .gold_v2_controller import Controller,verify_account,outstanding,status
from .gold_v2_recovery import synchronize_terminal_entries
from .gold_v2_mark_entry import prepare_mark,VERSION as ENTRY_VERSION,MODEL
from .gold_v2_hybrid import MARK_SOURCE
from .gold_v2_engine import quality,features
from .gold_v2_feed_diagnostics import anomalies
from contextlib import ExitStack
from .gold_v22_entry_policy import hold_policy,project_reference,PolicyUnavailable

MANAGEMENT_SOURCE="delta_demo_mark_completed_bars"

MANAGEMENT_WINDOW_BARS=500

def management_report(bars,as_of,*,signal_boundary=None):
    q=quality(bars,300,as_of)
    selected=bars
    if (q=="historical_extreme_range_unverified"
            and type(signal_boundary) is int and signal_boundary%300==0):
        flags=anomalies(bars)
        # Prefer the established 500-bar fallback. The shorter window
        # is management-only; preserve original history for reconciliation.
        for window in (MANAGEMENT_WINDOW_BARS,201):
            if len(bars)<=window:
                continue
            recent=bars[-window:]
            if (recent[0].ts<=signal_boundary<=recent[-1].ts
                    and flags and all(x["close_timestamp"]<recent[0].ts for x in flags)
                    and quality(recent,300,as_of)=="observed"
                    and not anomalies(recent)):
                selected=recent
                q="observed"
                break
    warning_only=q in ("extreme_range_unverified","historical_extreme_range_unverified")
    # Relax range diagnostics only for an identified episode within the
    # available history; never relax ownership or episode-history checks.
    warning_only=warning_only and type(signal_boundary) is int and signal_boundary%300==0 and bars[0].ts<=signal_boundary<=bars[-1].ts
    usable=q=="observed" or warning_only
    out={"symbol":"XAUTUSD","signal_source":MANAGEMENT_SOURCE,
            "as_of":as_of,"status":"observed" if usable else "data_unusable",
            "data_quality":q,"features":{300:features(selected)} if usable else {}}
    if warning_only:
        out["management_scope"]="tighten_stop_only"
    if selected is not bars:
        out["management_window"]={"bars":len(selected),"original_bars":len(bars),
                                  "first_close":selected[0].ts,"last_close":selected[-1].ts,
                                  "basis":"fixed_recent_window_pre_episode_anomalies"}
    return out

class MarkController(Controller):
    """Same account-scoped episode lifecycle, with explicit mark entry preparation."""
    def __init__(self,*args,adaptive_entry=False,strategy_policy_path=None,**kwargs):
        super().__init__(*args,**kwargs)
        self.adaptive_entry=adaptive_entry is True
        if strategy_policy_path is not None and not self.adaptive_entry:
            raise ValueError("strategy_policy_requires_adaptive_entry")
        self.strategy_policy_path=strategy_policy_path

    def entry_cycle(self,reference,*,ref_ticker=None,reference_pid=None):
        if not self.enabled:return status("disabled",execution_effect="none")
        account=verify_account(self.broker,self.expected)
        synchronize_terminal_entries(self.orders,self.episodes,account)
        if outstanding(self.episodes) or self.orders.unresolved():
            return status("unresolved_episode_or_order")
        if self.pending_management():return status("unresolved_management")
        if reference.get("signal_source")!=MARK_SOURCE or reference.get("execution_eligible") is not False:
            return status("wrong_mark_source")
        if self.strategy_policy_path is None:
            return self._prepare_and_dispatch_mark(reference,ref_ticker,reference_pid,account)
        with ExitStack() as stack:
            try:
                policy=stack.enter_context(hold_policy(self.strategy_policy_path))
                reference=project_reference(reference,policy)
            except PolicyUnavailable as exc:
                return status("strategy_policy_unavailable",policy_reason=str(exc))
            return self._prepare_and_dispatch_mark(reference,ref_ticker,reference_pid,account,policy=policy)

    def _prepare_and_dispatch_mark(self,reference,ref_ticker,reference_pid,account,*,policy=None):
        anchor=self.clock()
        result,context=prepare_mark(self.broker,reference,ref_ticker,reference_pid=reference_pid,
             expected_gold_account=account,allocation_fraction=self.allocation,clock=self.clock,
             adaptive_entry=self.adaptive_entry)
        if result["status"]!="proposed":
            return status(result["status"],**({"entry_scoring":result["entry_scoring"]} if "entry_scoring" in result else {}))
        if result.get("version")!=ENTRY_VERSION or result.get("model_version")!=MODEL or result.get("signal_source")!=MARK_SOURCE:
            raise ValueError("wrong_prepared_source")
        provenance={k:result[k] for k in ("signal_source","model_version","entry_family","research_quote_pair")}
        if "entry_scoring" in result:provenance["entry_scoring"]=result["entry_scoring"]
        if policy is not None:
            active={c["family"] for c in reference["mark_report"]["candidates"]}
            if result["entry_family"] not in active:
                return status("strategy_policy_prepared_family_mismatch")
            provenance.update(strategy_policy_version=policy["version"],strategy_policy_revision=policy["revision"])
        return self._dispatch_prepared(reference["mark_report"],result,context,account,anchor,
                                       result["signal_atr"],provenance=provenance)

    def cycle(self,reference,history=(),*,ref_ticker=None,reference_pid=None,demo_as_of=None):
        if not self.enabled:return status("disabled",execution_effect="none")
        rows=outstanding(self.episodes)
        if len(rows)>1:return status("multiple_unresolved_episodes")
        if rows:
            seed=rows[0][1]
            if seed.get("signal_provenance",{}).get("signal_source")!=MARK_SOURCE:
                return status("wrong_episode_source")
            # Use demo-price bars, not absolute production levels. Even with
            # unavailable market history, reconcile receipts and exchange exits.
            at=int(self.clock()) if demo_as_of is None else demo_as_of
            report=management_report(history,at,signal_boundary=seed.get("signal_boundary"))
            result=self.manage_cycle(report,history,seed)
            # Diagnostic metadata only: preserve the management result and all checks.
            if result.get("status")=="market_data_unavailable" or report.get("management_scope")=="tighten_stop_only":
                result={**result,"management_data_quality":report.get("data_quality")}
            return result
        return self.entry_cycle(reference,ref_ticker=ref_ticker,reference_pid=reference_pid)
