"""Trusted local isolated executor; not a live deployment or public HTTP endpoint."""
from pathlib import Path
import approval_execution
from approval_retention_install import activate
from approval_activation_reconcile import reconcile

def execute(db,policy,operator,request_id,fingerprint,commit_sha,root,manifest,signature,public_key):
    root=Path(root)
    if str(root)!=str(root.resolve()) or not (root/"ISOLATED_TEST_ONLY").is_file():
        raise PermissionError("isolated canonical target required")
    approval_execution.claim(db,policy,operator,request_id,fingerprint,commit_sha,activation_root=str(root))
    try:
        activate(root,commit_sha,manifest,signature=signature,public_key=public_key)
        if reconcile(root,commit_sha,manifest,signature,public_key)!="verified_active":
            raise RuntimeError("activation not verified")
    except Exception:
        # A failure may occur after the atomic switch; never retry automatically.
        approval_execution.record_outcome(db,request_id,"unknown")
        raise
    approval_execution.record_outcome(db,request_id,"succeeded")
    return {"request_id":request_id,"commit_sha":commit_sha,"status":"succeeded","executed":True,"environment":"isolated-test"}
