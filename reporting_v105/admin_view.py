"""Read-only enrichment at the Admin registration boundary, never preflight."""
import time
from .analytics import metrics
from .contract import COMMIT, MANIFEST, fresh
from .publish import safe, read

CHECKS = {"current_exposure_verified","demo_account","entry_control","exclusive_controller",
          "no_inflight_submission","protective_management","runtime_release_verified","state_fresh"}


def health(legacy, manager, reader=read, clock=time.time):
    # No generic report, cached or live, can serve as approval or a control.
    out = dict(legacy, execution_effect="none",operation_authorized=False,
               execution_readiness="unconfirmed",reporting=None,
               limitation="Current Gold observation only. Historical attribution and control authority are separate.")
    snap = safe(reader)
    if snap is not None:
        out["reporting"] = metrics(snap)
    try:
        evidence = manager.inspect("gold_control_observe",dict(action="gold_postdeploy_verify",
                                   commit_sha=COMMIT,manifest_sha256=MANIFEST))
    except (OSError,RuntimeError,PermissionError,ValueError,KeyError,TimeoutError):
        evidence = None
    now = clock()
    bound = (isinstance(evidence,dict) and evidence.get("action")=="gold_postdeploy_verify"
             and evidence.get("symbol")=="XAUTUSD" and evidence.get("environment")=="demo"
             and evidence.get("commit_sha")==COMMIT and evidence.get("manifest_sha256")==MANIFEST
             and evidence.get("execution_effect")=="none" and evidence.get("operation_authorized") is False
             and fresh(evidence.get("observed_at"),now,30) and type(evidence.get("checks"))==dict
             and set(evidence["checks"])==CHECKS and all(type(x)==bool for x in evidence["checks"].values()))
    out["exact_checks"] = evidence["checks"] if bound else None
    out["exact_observed_at"] = evidence["observed_at"] if bound else None
    current = bool(snap and snap["runtime_fresh"] and fresh(snap["observed_at"],now))
    out.update(runtime_fresh=current, runtime_age_seconds=now-snap["observed_at"] if current else None,
               controller_status=snap["controller"] if current else "unknown")
    if "reported_controller_status" in out:
        out["reported_controller_status"]=out["controller_status"] if current else None
    if current and bound and evidence.get("status")=="observed" and all(evidence["checks"].values()):
        out["execution_readiness"]="postconditions_verified"
        out["broker_position_state"]=snap["position_state"]
        out["protective_management_state"]="verified_at_observation"
    return out


def reconciliation(original, reader=read):
    # Retain the original exact check status and digest unmodified. No inference
    # about account-wide history from a smaller execution-journal cohort.
    s=safe(reader)
    if s and original.get("commit_sha")==COMMIT and original.get("manifest_sha256")==MANIFEST:
        return dict(original,execution_journal=metrics(s),accounting_pending=s["pending"],
                    undated=s["undated"],history_scope="Gold operational journal since 2026-12-01 IST",
                    reconciliation_warning=original.get("status")!="observed")
    return original


def wrap(tool,manager,reader=read,clock=time.time):
    from functools import wraps
    if manager is None:
        return tool
    if tool.__name__ in ("gold_execution_health","gold_control_status"):
        @wraps(tool)
        def report():
            return health(tool(),manager,reader,clock)
        return report
    if tool.__name__=="gold_reconcile":
        @wraps(tool)
        def historical(*args,**kwargs):
            return reconciliation(tool(*args,**kwargs),reader)
        return historical
    return tool
