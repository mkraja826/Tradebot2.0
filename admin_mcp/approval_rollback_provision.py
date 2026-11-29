"""Offline signer-side provisioning only; never import gateway approval rows."""
import os
import pwd
import sqlite3
from contextlib import closing
from pathlib import Path
from approval_rollback_service import protected
from enrollment_controller import begin,finish
from enrollment_store import initialize_enrollment
import json

def provision(operator,challenge=None,response=None):
    uid=pwd.getpwnam("recover-rollback").pw_uid
    if uid<=0 or os.geteuid()!=uid: raise PermissionError("signer identity required")
    state=Path("/var/lib/recover-rollback")
    config=Path("/etc/recover-rollback")
    protected(state,uid,0o700,True)
    protected(state/"approvals.sqlite",uid,0o600)
    protected(config,0,0o755,True)
    protected(config/"policy.json",0,0o644)
    policy=json.loads((config/"policy.json").read_text())
    with closing(sqlite3.connect((state/"approvals.sqlite").as_uri()+"?mode=rw",uri=True)) as db:
        initialize_enrollment(db)
        if challenge is None and response is None:
            return begin(db,operator,policy)
        return finish(db,operator,policy,challenge,response)
