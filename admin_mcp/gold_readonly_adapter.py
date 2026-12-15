"""Observation-only Gold backend adapter. No operational mutation methods.

The provisioner must pin the reviewed candidate and supply a privately
configured read-only evidence provider. Probe results do not prove writer
exclusion, journal repair, protective continuity or deployment authority.
"""
import time
from contextlib import contextmanager
from gold_control_client import CHECKS,binding,hex_value
from gold_control_backend import digest

class ReadOnlyAdapter:
    def __init__(self,commit_sha,manifest_sha256,probe,*,clock=time.time):
        self.commit=hex_value(commit_sha,40);self.manifest=hex_value(manifest_sha256,64)
        self.probe=probe;self.clock=clock

    def observe(self,expected):
        action=expected["action"]
        if expected!=binding(action,self.commit,self.manifest):
            raise PermissionError("unprovisioned Gold release")
        checks={k:False for k in CHECKS[action]}
        raw=self.probe()
        if (type(raw) is not dict or raw.get("symbol")!="XAUTUSD" or raw.get("environment")!="demo"
                or raw.get("journal_read_only") is not True or raw.get("broker_requests")!="GET only"
                or raw.get("operation_authorized") is not False or raw.get("execution_effect")!="none"):
            raise ValueError("invalid read-only evidence scope")
        observed=raw.get("observed_at")
        fresh=type(observed) is int and 0<=int(self.clock())-observed<=30
        scoped=raw.get("demo_identity_verified") is True
        coherent=(raw.get("broker_snapshot_unchanged") is True and raw.get("active_orders_complete") is True)
        complete=raw.get("complete_fill_history") is True
        count=raw.get("outstanding_episodes");after=raw.get("outstanding_episodes_after_read")
        replay=raw.get("recovery_replay_status")
        attributed=(type(count) is int and count==1 and type(after) is int and after==1
                    and replay in ("closed","terminal_no_fill","owned_open"))
        evidence={"observed_at":observed,"demo_identity_verified":scoped,
                  "broker_snapshot_unchanged":coherent,"complete_fill_history":complete,
                  "historical_attribution":bool(attributed),"replay_status":replay,
                  "outstanding_episodes":count,"outstanding_after_read":after,
                  "position_state":raw.get("position_state"),"bracket_state":raw.get("bracket_state"),
                  "unresolved_order_count":raw.get("unresolved_order_count"),
                  "pending_management_count":raw.get("pending_management_count")}
        verified={
            "demo_account":scoped and fresh,
            "state_fresh":scoped and fresh and coherent,
            "complete_exchange_history":scoped and fresh and coherent and complete,
            "historical_attribution":scoped and fresh and coherent and complete and attributed,
        }
        # Only evidence directly established by the probe is promoted.
        # Even zero outstanding orders cannot prove there is no in-flight
        # submission; successful replay does not prove journal consistency.
        for name in checks:
            checks[name]=verified.get(name,False)
        return {"checks":checks,"evidence_digest":digest(evidence)}

    @contextmanager
    def exclusive(self,expected):
        raise PermissionError("read-only adapter has no exclusive writer boundary")
        yield

    def apply(self,expected,**kwargs):
        raise PermissionError("read-only adapter has no effect handler")
