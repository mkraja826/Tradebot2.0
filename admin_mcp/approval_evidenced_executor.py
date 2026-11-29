"""Offline candidate; evidence callback must be a trusted authenticated IPC client."""
import approval_execution

def dry_run(db,policy,operator,request_id,fingerprint,commit_sha,evidence):
    approval_execution.claim(db,policy,operator,request_id,fingerprint,commit_sha)
    if evidence(request_id,fingerprint,commit_sha)!=request_id:
        raise RuntimeError("evidence acknowledgment missing")
    approval_execution.record_outcome(db,request_id,"dry_run_completed")
    return {"request_id":request_id,"commit_sha":commit_sha,"status":"dry_run_completed","executed":False}

def isolated_dry_run(db,policy,operator,request_id,fingerprint,commit_sha):
    """Trusted local entrypoint; fixed service identity and socket, no fallback."""
    import pwd
    import os
    from approval_evidence_ipc import submit
    approval_uid=pwd.getpwnam("recover-approval").pw_uid
    evidence_uid=pwd.getpwnam("recover-evidence").pw_uid
    if approval_uid<=0 or evidence_uid<=0 or approval_uid==evidence_uid or os.geteuid()!=approval_uid:
        raise PermissionError("invalid executor identity")
    def evidence(*args):
        return submit("/run/recover-evidence/evidence.sock",evidence_uid,*args)
    return dry_run(db,policy,operator,request_id,fingerprint,commit_sha,evidence)
