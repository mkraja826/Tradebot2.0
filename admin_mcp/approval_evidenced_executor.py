"""Offline candidate; evidence callback must be a trusted authenticated IPC client."""
import approval_execution

def dry_run(db,policy,operator,request_id,fingerprint,commit_sha,evidence):
    approval_execution.claim(db,policy,operator,request_id,fingerprint,commit_sha)
    if evidence(request_id,fingerprint,commit_sha)!=request_id:
        raise RuntimeError("evidence acknowledgment missing")
    approval_execution.record_outcome(db,request_id,"dry_run_completed")
    return {"request_id":request_id,"commit_sha":commit_sha,"status":"dry_run_completed","executed":False}
