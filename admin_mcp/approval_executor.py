"""Offline simulation only. No deployment, subprocess, network or service hooks."""
import approval_execution

def dry_run(db, policy, operator, request_id, fingerprint, commit_sha):
    """Trusted local caller only; consumes approval even in simulation.
    Never use this ledger for a later real deployment.
    """
    approval_execution.claim(db, policy, operator, request_id, fingerprint, commit_sha)
    # A crash after claim leaves the request consumed, never retried.
    approval_execution.record_outcome(db, request_id, "dry_run_completed")
    return {"request_id":request_id,"commit_sha":commit_sha,
            "status":"dry_run_completed","executed":False}
