"""Offline signer-side provisioning only; never import gateway approval rows."""
import os
import pwd
import sqlite3
from contextlib import closing
from pathlib import Path
from approval_rollback_service import protected,protected_read,check_sidecars,protected_database
from enrollment_controller import begin,finish
from enrollment_store import initialize_enrollment
import json

STATE=Path("/var/lib/recover-rollback")
CONFIG=Path("/etc/recover-rollback")
SIGNER_ACCOUNT="recover-rollback"

def provision(operator,challenge=None,response=None):
    uid=pwd.getpwnam(SIGNER_ACCOUNT).pw_uid
    if uid<=0 or os.geteuid()!=uid: raise PermissionError("signer identity required")
    state=STATE
    config=CONFIG
    protected(state,uid,0o700,True)
    protected(state/"approvals.sqlite",uid,0o600)
    protected(config,0,0o755,True)
    protected(config/"policy.json",0,0o644)
    policy=json.loads(protected_read(config/"policy.json",0,0o644,65536))
    check_sidecars(state,uid)
    with protected_database(state,uid) as db:
        initialize_enrollment(db)
        if challenge is None and response is None:
            return begin(db,operator,policy)
        return finish(db,operator,policy,challenge,response)

def provision_intent(operator,source,target,root):
    """Offline trusted signer operator only; return immutable review data."""
    import approval_intent
    uid=pwd.getpwnam(SIGNER_ACCOUNT).pw_uid
    if uid<=0 or os.geteuid()!=uid: raise PermissionError("signer identity required")
    state=STATE
    config=CONFIG
    protected(state,uid,0o700,True)
    protected(state/"approvals.sqlite",uid,0o600)
    protected(config,0,0o755,True)
    protected(config/"policy.json",0,0o644)
    policy=json.loads(protected_read(config/"policy.json",0,0o644,65536))
    check_sidecars(state,uid)
    with protected_database(state,uid) as db:
        rid,fp=approval_intent.create(db,policy,operator,"rollback_version",{"from_commit":source,"commit_sha":target,"root":root})
        intent,actual=approval_intent.load(db,rid,operator)
        return {"intent":intent,"fingerprint":actual}
