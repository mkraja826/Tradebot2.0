"""Read-only snapshot for a separately privileged audit collector.
Not an independent trust boundary until collector isolation is provisioned.
"""
import json
import hashlib

def snapshot(db):
    if db.in_transaction:
        raise RuntimeError("dedicated read connection required")
    db.execute("BEGIN")
    try:
        claims=db.execute("SELECT request_id,fingerprint,operator,commit_sha,claimed_at FROM execution_claims ORDER BY request_id").fetchall()
        events=db.execute("SELECT event_id,request_id,event,at FROM execution_audit ORDER BY event_id").fetchall()
        payload=json.dumps({"version":1,"claims":claims,"events":events},sort_keys=True,separators=(",",":"),ensure_ascii=True).encode("ascii")
        return payload,hashlib.sha256(payload).hexdigest()
    finally:
        db.rollback()
