"""Gold-only host adapter; no caller-selected sockets, commands, service or account.

The root host ledger owns request authorization. The separately provisioned Gold
backend must atomically recheck the bound state and provide verified receipts.
An absent backend is not a successful operation.
"""
import json
import os
import re
import socket
import stat
import struct
import time
from pathlib import Path

SOCKET=Path("/run/recover-gold-ops/control.sock")
MUTATIONS=("gold_entry_pause","gold_checkpoint","gold_release_deploy","gold_release_rollback","gold_resume")
READS=("gold_reconcile","gold_postdeploy_verify")
BASE=("demo_account","exclusive_controller","state_fresh","no_inflight_submission")
CHECKS={
    "gold_entry_pause":BASE+("protective_management","entry_control"),
    "gold_checkpoint":BASE+("entry_paused","safe_checkpoint","journal_consistency"),
    "gold_release_deploy":BASE+("entry_paused","protective_management","complete_checkpoint","independent_review","rollback_ready","release_verified"),
    "gold_release_rollback":BASE+("entry_paused","protective_management","journal_compatibility","prior_release_verified","rollback_ready","independent_review"),
    "gold_resume":BASE+("entry_paused","protective_management","journal_consistency","reconciled","release_verified","independent_review","operating_window","reporting_session"),
    "gold_reconcile":("demo_account","state_fresh","complete_exchange_history","historical_attribution","journal_consistency"),
    "gold_postdeploy_verify":BASE+("runtime_release_verified","protective_management","entry_control","journal_consistency","reconciled"),
}
EFFECTS={"gold_entry_pause":"entry_pause_verified","gold_checkpoint":"checkpoint_verified",
         "gold_release_deploy":"release_switch_verified","gold_release_rollback":"rollback_verified",
         "gold_resume":"entry_resume_verified"}

# Exact reviewed Gold demo amendment only. Never accept alternate identities.
FLAT_HISTORY_SCOPE=("f6950d60adebae02bc16f08b37afb90bc3046d1c",
    "2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb")

def checks_for(expected):
    action=expected["action"]
    checks=CHECKS[action]
    from gold_release_registry import V22_REVIEW_POLICY
    v22=(V22_REVIEW_POLICY['commit'],V22_REVIEW_POLICY['manifest_sha256'])
    if (expected.get("commit_sha"),expected.get("manifest_sha256")) not in (FLAT_HISTORY_SCOPE,v22):
        return checks
    if action=="gold_resume":
        return tuple(k for k in checks if k not in ("journal_consistency","reconciled"))+("current_flat_verified",)
    if action=="gold_postdeploy_verify":
        return tuple(k for k in checks if k not in ("journal_consistency","reconciled"))+("current_exposure_verified",)
    return checks

def hex_value(v,n):
    if type(v) is not str or not re.fullmatch("[0-9a-f]{"+str(n)+"}",v):raise ValueError("invalid digest")
    return v

def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate response field")
        d[k]=v
    return d

def binding(action,commit_sha,manifest_sha256):
    if action not in CHECKS:raise ValueError("unsupported Gold action")
    return {"action":action,"symbol":"XAUTUSD","environment":"demo",
            "commit_sha":hex_value(commit_sha,40),"manifest_sha256":hex_value(manifest_sha256,64)}

def protected_socket():
    for p in reversed(SOCKET.parents):
        s=p.lstat()
        if s.st_uid!=0 or s.st_mode&0o022 or not stat.S_ISDIR(s.st_mode):raise PermissionError("untrusted socket parent")
    s=SOCKET.lstat()
    if s.st_uid!=0 or s.st_mode&0o022 or not stat.S_ISSOCK(s.st_mode):raise PermissionError("untrusted socket")

def transport(method,**fields):
    if method not in ("observe","plan","execute"):raise ValueError("unsupported method")
    protected_socket()
    request=json.dumps(dict(method=method,**fields),sort_keys=True,separators=(",",":"),allow_nan=False).encode()
    if len(request)>8192:raise ValueError("oversized request")
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
        # Fresh authenticated history is required by both observation and plan.
        # Waiting longer changes no authorization, state binding or retry rule.
        if fields.get("action") in ('gold_checkpoint','gold_release_deploy','gold_release_rollback'):timeout=360 if method=="execute" else 60
        else:timeout=120 if method=="execute" else (60 if fields.get("action") in (*READS,*MUTATIONS) else 5)
        sock.settimeout(timeout)
        sock.connect(str(SOCKET))
        peer=sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i"))
        if struct.unpack("3i",peer)[1]!=0:raise PermissionError("wrong Gold backend identity")
        sock.sendall(request+b"\n")
        data=bytearray()
        while b"\n" not in data:
            raw=sock.recv(min(8193-len(data),4096))
            if not raw:raise RuntimeError("incomplete backend response")
            data.extend(raw)
            if len(data)>8192:raise ValueError("oversized backend response")
        line,tail=bytes(data).split(b"\n",1)
        if tail:raise ValueError("unexpected response framing")
    return json.loads(line,object_pairs_hook=unique)

def checked_observation(raw,expected,*,now):
    fields=set(expected)|{"observed_at","state_digest","checks","execution_effect","operation_authorized"}
    if type(raw) is not dict or set(raw)!=fields or any(raw[k]!=v for k,v in expected.items()):
        raise ValueError("backend scope mismatch")
    if raw["execution_effect"]!="none" or raw["operation_authorized"] is not False:
        raise ValueError("observation cannot authorize")
    at=raw["observed_at"]
    if type(at) is not int or not 0<=now-at<=30:raise ValueError("stale backend observation")
    hex_value(raw["state_digest"],64)
    checks=raw["checks"]
    if type(checks) is not dict or set(checks)!=set(checks_for(expected)) or any(type(v) is not bool for v in checks.values()):
        raise ValueError("invalid backend checks")
    return raw

class Control:
    def __init__(self,*,call=transport,clock=time.time):
        self.call=call;self.clock=clock

    def observe(self,action,commit_sha,manifest_sha256):
        expected=binding(action,commit_sha,manifest_sha256)
        try:
            raw=checked_observation(self.call("observe",**expected),expected,now=int(self.clock()))
        except (OSError,ValueError,RuntimeError,TypeError,KeyError):
            return dict(expected,status="backend_unavailable_or_unverified",state_digest=None,checks={},
                        operation_authorized=False,execution_effect="none")
        return dict(raw,status="observed" if all(raw["checks"].values()) else "prerequisites_unverified")

    def plan(self,action,commit_sha,manifest_sha256,state_digest):
        if action not in MUTATIONS:raise ValueError("not a mutation")
        expected=binding(action,commit_sha,manifest_sha256)
        state_digest=hex_value(state_digest,64)
        raw=checked_observation(self.call("plan",**expected,state_digest=state_digest),expected,now=int(self.clock()))
        if raw["state_digest"]!=state_digest or not all(raw["checks"].values()):
            raise PermissionError("Gold prerequisites or state binding unverified")
        # Stable exact state binding for the existing host approval ledger.
        return dict(expected,state_digest=state_digest,checks=raw["checks"],operation_authorized=False,execution_effect="none")

    def execute(self,action,commit_sha,manifest_sha256,state_digest,*,request_id,fingerprint):
        # The host controller has already persisted its one-shot claim.
        self.plan(action,commit_sha,manifest_sha256,state_digest)
        expected=dict(binding(action,commit_sha,manifest_sha256),state_digest=hex_value(state_digest,64),
                      request_id=hex_value(request_id,64),fingerprint=hex_value(fingerprint,64))
        raw=self.call("execute",**expected)
        fields=set(expected)|{"status","execution_effect","postcondition_verified"}
        if action=='gold_checkpoint':fields.add('checkpoint_manifest_sha256')
        if (type(raw) is not dict or set(raw)!=fields
                or any(raw[k]!=v for k,v in expected.items())
                or raw["status"]!="succeeded" or raw["execution_effect"]!=EFFECTS[action]
                or raw["postcondition_verified"] is not True):
            raise RuntimeError("Gold execution outcome unconfirmed; do not replay")
        if action=='gold_checkpoint':hex_value(raw['checkpoint_manifest_sha256'],64)
        return raw
