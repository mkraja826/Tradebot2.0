"""Offline authorization claim and audit ledger. No subprocess or deployment calls."""
import re
import secrets
import time
import approval_intent

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS execution_claims (
        request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
        operator TEXT NOT NULL, commit_sha TEXT NOT NULL,
        claimed_at INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS execution_audit (
        event_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL,
        event TEXT NOT NULL, at INTEGER NOT NULL)""")
    db.commit()

def claim(db, policy, operator, request_id, fingerprint, commit_sha, *, activation_root=None, source=None):
    """Trusted executor boundary only. Claim is not proof of execution."""
    if not isinstance(request_id,str) or not re.fullmatch(r"[0-9a-f]{64}",request_id):
        raise ValueError("invalid request")
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        action="deploy_version" if activation_root is None else "activate_isolated"
        parameters={"commit_sha":commit_sha} if activation_root is None else {"commit_sha":commit_sha,"root":activation_root}
        if activation_root == approval_intent.VM_ROOT and source is None:
            action="initialize_admin"
        if source is not None:
            if activation_root is None: raise PermissionError("upgrade root required")
            action="upgrade_admin" if activation_root == approval_intent.VM_ROOT else "upgrade_isolated"
            parameters["from_commit"]=source
        if operator not in policy["operators"] or action not in policy["allowed_actions"]:
            raise PermissionError("policy denied")
        intent, actual = approval_intent.load(db,request_id,operator)
        if not isinstance(fingerprint,str) or not secrets.compare_digest(actual,fingerprint):
            raise PermissionError("fingerprint mismatch")
        if intent["action"] != action or intent["parameters"] != parameters or not isinstance(commit_sha,str) or not re.fullmatch(r"[0-9a-f]{40}",commit_sha):
            raise PermissionError("target mismatch")
        row = db.execute("""SELECT a.approved_at FROM recorded_approvals a
            JOIN credentials c ON c.id=a.credential_id AND c.operator=a.operator
            WHERE a.request_id=? AND a.operator=? AND a.fingerprint=?""",
            (request_id,operator,fingerprint)).fetchone()
        now = int(time.time())
        if not row or not intent["created"] <= row[0] <= now < intent["expires"]:
            raise PermissionError("approval unavailable")
        if db.execute("SELECT 1 FROM execution_claims WHERE request_id=?",(request_id,)).fetchone():
            raise PermissionError("already claimed")
        db.execute("INSERT INTO execution_claims VALUES (?,?,?,?,?)",
                   (request_id,fingerprint,operator,commit_sha,now))
        db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",
                   (request_id,"claimed",now))
        db.commit()
        return {"request_id":request_id,"commit_sha":commit_sha,"status":"claimed"}
    except BaseException:
        db.rollback()
        raise

def record_outcome(db, request_id, outcome):
    """Trusted executor reports outcome; never automatically retry a claim."""
    if outcome not in ("succeeded","failed","unknown","dry_run_completed"):
        raise ValueError("invalid outcome")
    if db.in_transaction:
        raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute("SELECT 1 FROM execution_claims WHERE request_id=?",(request_id,)).fetchone():
            raise ValueError("no claim")
        if db.execute("SELECT 1 FROM execution_audit WHERE request_id=? AND event!='claimed'",(request_id,)).fetchone():
            raise ValueError("outcome already recorded")
        db.execute("INSERT INTO execution_audit(request_id,event,at) VALUES (?,?,?)",
                   (request_id,outcome,int(time.time())))
        db.commit()
    except BaseException:
        db.rollback()
        raise

