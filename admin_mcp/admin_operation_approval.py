"""Controller-side passkey claims. Executor processes never open this ledger."""
from contextlib import closing
import secrets
import time
import approval_intent
from admin_operation_spec import ACTION, ENV, check_intent, check_parameters


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS operation_claims (
        request_id TEXT PRIMARY KEY, operator TEXT NOT NULL, fingerprint TEXT NOT NULL,
        claimed_at INTEGER NOT NULL, outcome TEXT NOT NULL)""")
    db.commit()


def claim(db, policy, operator, rid, fingerprint):
    if db.in_transaction: raise RuntimeError("dedicated connection required")
    db.execute("BEGIN IMMEDIATE")
    try:
        intent, actual = approval_intent.load(db, rid, operator)
        check_intent(intent)
        if (operator not in policy["operators"] or ACTION not in policy["allowed_actions"]
                or not isinstance(fingerprint, str) or not secrets.compare_digest(actual, fingerprint)):
            raise PermissionError("operation approval binding denied")
        row = db.execute("""SELECT a.approved_at FROM recorded_approvals a
            JOIN credentials c ON c.id=a.credential_id AND c.operator=a.operator
            WHERE a.request_id=? AND a.operator=? AND a.fingerprint=?""", (rid, operator, fingerprint)).fetchone()
        now = int(time.time())
        if not row or not intent["created"] <= row[0] <= now < intent["expires"]:
            raise PermissionError("passkey approval unavailable")
        if db.execute("SELECT 1 FROM operation_claims WHERE request_id=?", (rid,)).fetchone():
            raise PermissionError("operation already claimed")
        db.execute("INSERT INTO operation_claims VALUES (?,?,?,?,?)", (rid, operator, fingerprint, now, "unknown"))
        db.commit()
        return intent["parameters"]
    except BaseException:
        db.rollback()
        raise


class OperationManager:
    def __init__(self, policy, operator, connect, worker):
        self.policy, self.operator, self.connect, self.worker = policy, operator, connect, worker

    def request(self, operation, arguments):
        from admin_operation_spec import validate
        validate(operation, arguments)
        if ACTION not in self.policy["allowed_actions"]: raise PermissionError("operations disabled")
        plan = self.worker("plan", operation=operation, arguments=arguments)
        parameters = dict(operation=operation, arguments=arguments, plan_digest=plan["plan_digest"])
        check_parameters(parameters)
        with closing(self.connect()) as db:
            initialize(db)
            rid, fp = approval_intent.create(db, self.policy, self.operator, ACTION, parameters)
        return {"request_id":rid, "fingerprint":fp, "operation":operation,
                "status":"pending_passkey_approval", "execution_effect":"none",
                "approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid}

    def execute(self, rid, fingerprint):
        with closing(self.connect()) as db:
            initialize(db)
            parameters = claim(db, self.policy, self.operator, rid, fingerprint)
            # Claim survives worker disconnects/crashes. Never retry a consumed request.
            result = self.worker("execute", **parameters)
            if result.get("status") not in ("succeeded", "failed"):
                raise RuntimeError("executor outcome unconfirmed")
            with db:
                db.execute("UPDATE operation_claims SET outcome=? WHERE request_id=? AND outcome='unknown'",
                           (result["status"], rid))
            return dict(result, request_id=rid, environment=ENV)

    def status(self, rid):
        with closing(self.connect()) as db:
            initialize(db)
            row = db.execute("SELECT outcome,claimed_at FROM operation_claims WHERE request_id=? AND operator=?",
                             (rid, self.operator)).fetchone()
        return {"request_id":rid, "status":row[0] if row else "not_claimed",
                "claimed_at":row[1] if row else None, "execution_effect":"none"}
