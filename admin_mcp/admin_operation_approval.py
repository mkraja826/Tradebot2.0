"""Controller-side passkey claims. Executor processes never open this ledger."""
from contextlib import closing
import secrets
import time
import json
import approval_intent
from admin_operation_spec import ACTION, ENV, canonical, check_intent, check_parameters


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS operation_claims (
        request_id TEXT PRIMARY KEY, operator TEXT NOT NULL, fingerprint TEXT NOT NULL,
        claimed_at INTEGER NOT NULL, outcome TEXT NOT NULL)""")
    columns={row[1] for row in db.execute("PRAGMA table_info(operation_claims)")}
    for name,kind in (("result_json","TEXT"),("completed_at","INTEGER")):
        if name not in columns:
            db.execute("ALTER TABLE operation_claims ADD COLUMN "+name+" "+kind)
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
        from connector_authorization import require_authorization, FIELD
        from host_operation_spec import standalone_passkey
        parameters = intent['parameters']
        if standalone_passkey(parameters['operation'], parameters['arguments']):
            policy = {k:v for k,v in policy.items() if k != FIELD}
        require_authorization(db,policy,operator,intent,fingerprint)
        now = int(time.time())
        if db.execute("SELECT 1 FROM operation_claims WHERE request_id=?", (rid,)).fetchone():
            raise PermissionError("operation already claimed")
        db.execute("INSERT INTO operation_claims(request_id,operator,fingerprint,claimed_at,outcome) VALUES (?,?,?,?,?)",
                   (rid, operator, fingerprint, now, "unknown"))
        db.commit()
        return intent["parameters"]
    except BaseException:
        db.rollback()
        raise


class OperationManager:
    def __init__(self, policy, operator, connect, worker):
        self.policy, self.operator, self.connect, self.worker = policy, operator, connect, worker

    def history(self):
        with closing(self.connect()) as db:
            initialize(db)
            rows=db.execute('SELECT request_id,outcome,claimed_at,completed_at,result_json FROM operation_claims WHERE operator=? ORDER BY claimed_at DESC LIMIT 20',(self.operator,)).fetchall()
        records=[]
        for rid,outcome,claimed,completed,raw in rows:
            try:effect=json.loads(raw).get('execution_effect','unrecorded') if raw else 'unrecorded'
            except (ValueError,AttributeError):effect='unknown'
            if not isinstance(effect,str) or len(effect)>160:effect='unknown'
            records.append(dict(request_id=rid,status=outcome,claimed_at=claimed,completed_at=completed,execution_effect=effect))
        return dict(records=records,scope='durable_execution_claims',execution_effect='none')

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
        from connector_authorization import connector_authorized
        from host_operation_spec import standalone_passkey
        if (not standalone_passkey(operation,arguments)
                and connector_authorized(self.policy,self.operator,intent=dict(operator=self.operator,action=ACTION,created=int(time.time())))):
            return dict(request_id=rid,fingerprint=fp,operation=operation,status='ready_to_execute',
                        authorization='authenticated_connector',execution_effect='none')
        return {"request_id":rid, "fingerprint":fp, "operation":operation,
                "status":"pending_passkey_approval", "execution_effect":"none",
                "approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid}

    def execute_shell(self,rid,fingerprint):
        with closing(self.connect()) as db:
            intent,actual=approval_intent.load(db,rid,self.operator)
            check_intent(intent)
            if actual!=fingerprint or intent['parameters']['operation'] not in ('shell_run','shell_cancel'):
                raise PermissionError('shell transaction required')
        return self.execute(rid,fingerprint)

    def execute(self, rid, fingerprint):
        with closing(self.connect()) as db:
            initialize(db)
            parameters = claim(db, self.policy, self.operator, rid, fingerprint)
            # Claim survives worker disconnects/crashes. Never retry a consumed request.
            from host_operation_spec import FIELDS as HOST_FIELDS
            if parameters['operation'] in HOST_FIELDS:
                from operation_ipc import call
                result=call('/run/recover-admin-host.sock',0,'execute',**parameters,request_id=rid,fingerprint=fingerprint)
            else:result = self.worker("execute", **parameters)
            if type(result) is not dict or result.get("status") not in ("succeeded", "failed"):
                raise RuntimeError("executor outcome unconfirmed")
            raw=canonical(result)
            if len(raw.encode())>8192 or not isinstance(result.get("execution_effect"),str):
                raise RuntimeError("bounded executor effect receipt required")
            with db:
                if db.execute("UPDATE operation_claims SET outcome=?,result_json=?,completed_at=? "
                              "WHERE request_id=? AND operator=? AND outcome='unknown'",
                              (result["status"],raw,int(time.time()),rid,self.operator)).rowcount!=1:
                    raise RuntimeError("operation receipt update conflict")
        # Return the durable record through a fresh connection, not a transient
        # worker reply that could disagree with later operation_status calls.
        return self.status(rid)

    def status(self, rid):
        with closing(self.connect()) as db:
            initialize(db)
            row = db.execute("SELECT outcome,claimed_at,result_json,completed_at FROM operation_claims WHERE request_id=? AND operator=?",
                             (rid, self.operator)).fetchone()
            if row and row[0]=='unknown' and row[2] is None:
                # Reconcile only the independently persisted root receipt. This
                # never sends another execution request or repeats a host effect.
                record=db.execute('SELECT payload,digest FROM admin_intents WHERE request_id=? AND operator=?',(rid,self.operator)).fetchone()
                try:
                    from host_operation_spec import FIELDS as HOST_FIELDS
                    intent=json.loads(record[0]) if record else None
                    if intent and intent['parameters']['operation'] in HOST_FIELDS:
                        if approval_intent.digest(record[0])!=record[1]:raise ValueError('intent evidence corrupted')
                        check_intent(intent)
                        from operation_ipc import call
                        result=call('/run/recover-admin-host.sock',0,'status',request_id=rid,fingerprint=record[1])
                        if (result.get('status') in ('succeeded','failed') and result.get('host_receipt_recorded') is True
                                and result.get('request_id')==rid and isinstance(result.get('execution_effect'),str)
                                and len(canonical(result).encode())<=8192):
                            with db:db.execute("UPDATE operation_claims SET outcome=?,result_json=?,completed_at=? WHERE request_id=? AND operator=? AND outcome='unknown' AND result_json IS NULL",
                                (result['status'],canonical(result),int(time.time()),rid,self.operator))
                            row=db.execute('SELECT outcome,claimed_at,result_json,completed_at FROM operation_claims WHERE request_id=? AND operator=?',(rid,self.operator)).fetchone()
                except (OSError,RuntimeError,ValueError,KeyError,TypeError):pass
        metadata={"request_id":rid,"environment":ENV,"status":row[0] if row else "not_claimed",
                  "claimed_at":row[1] if row else None,"completed_at":row[3] if row else None}
        if not row:return dict(metadata,execution_effect="none",effect_recorded=False)
        if row[2] is None:
            return dict(metadata,execution_effect="unknown" if row[0]=="unknown" else "unrecorded",
                        effect_recorded=False,evidence_gap="legacy_or_interrupted_operation_has_no_result_payload")
        try:
            result=json.loads(row[2])
            if type(result) is not dict or result.get("status")!=row[0] or not isinstance(result.get("execution_effect"),str):
                raise ValueError("invalid durable operation result")
        except (ValueError,TypeError):
            return dict(metadata,status="receipt_invalid",execution_effect="unknown",effect_recorded=False)
        return dict(result,**metadata,effect_recorded=True)
