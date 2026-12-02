"""Immutable approval intents. No execution or approval-granting API."""
import hashlib
import json
import re
import secrets
import time

TTL = 300
TARGET = ("mkraja826/Tradebot2.0", "isolated-test", "dry-run")

VM_ROOT = "/var/lib/recover-admin-v2/control"
VM_ENV = "recover-admin-vm"

def check_target(intent):
    if intent.get('environment')=='recover-admin-bootstrap' or intent.get('action')=='rollback_bootstrap':
        from bootstrap_rollback import check_intent
        check_intent(intent)
        return
    if intent.get("environment") == "recover-admin-operations" or intent.get("action") == "admin_operation":
        from admin_operation_spec import check_intent
        check_intent(intent)
        return
    if intent.get("environment") == VM_ENV:
        params = intent.get("parameters", {})
        if (intent.get("version") != 2 or intent.get("repository") != TARGET[0]
                or intent.get("mode") != "activation"
                or intent.get("action") not in ("initialize_admin", "upgrade_admin", "rollback_version")
                or set(params) != ({"commit_sha", "root"} if intent.get("action") == "initialize_admin"
                                   else {"commit_sha", "from_commit", "root"})
                or params["root"] != VM_ROOT
                or not all(isinstance(params[k], str) and re.fullmatch("[0-9a-f]{40}", params[k])
                           for k in (("commit_sha",) if intent.get("action") == "initialize_admin"
                                     else ("from_commit", "commit_sha")))
                or ("from_commit" in params and params["from_commit"] == params["commit_sha"])):
            raise ValueError("invalid Admin VM transaction")
        return
    if intent.get("action") in ("initialize_admin", "upgrade_admin"):
        raise ValueError("wrong VM environment")
    if intent.get("action") in ("activate_isolated","upgrade_isolated"):
        p=intent.get("parameters",{})
        if intent.get("version")!=2 or tuple(intent.get(k) for k in ("repository","environment","mode"))!=(*TARGET[:2],"activation") or set(p)!=({"commit_sha","root","from_commit"} if intent["action"]=="upgrade_isolated" else {"commit_sha","root"}) or not re.fullmatch(r"[0-9a-f]{40}",p["commit_sha"]) or not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",p["root"]):
            raise ValueError("activation target denied")
        if intent["action"]=="upgrade_isolated" and (not re.fullmatch(r"[0-9a-f]{40}",p["from_commit"]) or p["from_commit"]==p["commit_sha"]): raise ValueError("invalid source")
        return
    if intent.get('version') != 2 or tuple(intent.get(k) for k in ('repository','environment','mode')) != TARGET:
        raise ValueError('target denied')
DOMAIN = b"recover-admin-intent-v2\x00"

def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS admin_intents (
        request_id TEXT PRIMARY KEY,
        operator TEXT NOT NULL,
        payload TEXT NOT NULL,
        digest TEXT NOT NULL,
        expires INTEGER NOT NULL,
        created INTEGER NOT NULL
    )""")
    db.commit()

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False)

def digest(payload):
    return hashlib.sha256(DOMAIN + payload.encode("ascii")).hexdigest()

def create(db, policy, operator, action, parameters):
    """Trusted server caller only; policy is administrator-owned."""
    if not isinstance(operator, str) or operator not in policy["operators"]:
        raise ValueError("operator denied")
    if action not in ("deploy_version","rollback_version","rollback_bootstrap","activate_isolated","upgrade_isolated","upgrade_admin","initialize_admin","admin_operation") or action not in policy["allowed_actions"]:
        raise ValueError("action denied")
    if action=='rollback_bootstrap':
        from bootstrap_rollback import parameters as validate,ENV
        validate(parameters)
        now=int(time.time());rid=secrets.token_hex(32)
        intent=dict(version=2,repository=TARGET[0],environment=ENV,mode='rollback',request_id=rid,
                    operator=operator,action=action,parameters=parameters,created=now,expires=now+TTL)
        payload=canonical(intent);fp=digest(payload)
        with db:db.execute('INSERT INTO admin_intents VALUES (?,?,?,?,?,?)',(rid,operator,payload,fp,now+TTL,now))
        return rid,fp
    if action == "admin_operation":
        from admin_operation_spec import check_parameters, ENV
        check_parameters(parameters)
        now = int(time.time())
        rid = secrets.token_hex(32)
        value = {"version":2,"repository":TARGET[0],"environment":ENV,"mode":"execute",
                 "request_id":rid,"operator":operator,"action":action,"parameters":parameters,
                 "created":now,"expires":now+TTL}
        payload = canonical(value)
        fp = digest(payload)
        with db:
            db.execute("INSERT INTO admin_intents VALUES (?,?,?,?,?,?)", (rid,operator,payload,fp,now+TTL,now))
        return rid, fp
    expected={"commit_sha"} if action=="deploy_version" else {"commit_sha","root"} if action in ("activate_isolated","initialize_admin") else {"commit_sha","from_commit","root"}
    if type(parameters) is not dict or set(parameters) != expected:
        raise ValueError("invalid parameters")
    sha = parameters["commit_sha"]
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("exact commit required")
    vm = parameters.get("root") == VM_ROOT and action in ("initialize_admin", "upgrade_admin", "rollback_version")
    if action in ("initialize_admin", "upgrade_admin") and not vm:
        raise ValueError("VM root required")
    if action in ("rollback_version","upgrade_isolated","upgrade_admin"):
        source=parameters["from_commit"]
        root=parameters["root"]
        if not isinstance(source,str) or not re.fullmatch("[0-9a-f]{40}",source) or source==sha or not isinstance(root,str) or (not vm and not re.fullmatch("/tmp/[A-Za-z0-9_-]+",root)):
            raise ValueError("invalid isolated rollback target")
    if action=="activate_isolated" and (not isinstance(parameters["root"],str) or not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",parameters["root"])):
        raise ValueError("invalid activation root")
    now = int(time.time())
    request_id = secrets.token_hex(32)
    intent = {"version": 2, "repository": TARGET[0], "environment": TARGET[1], "mode": "activation" if action in ("activate_isolated","upgrade_isolated") else TARGET[2], "request_id": request_id, "operator": operator,
              "action": action, "parameters": dict(parameters),
              "created": now, "expires": now + TTL}
    if vm:
        intent.update(environment=VM_ENV, mode="activation")
        check_target(intent)
    payload = canonical(intent)
    fingerprint = digest(payload)
    with db:
        db.execute("INSERT INTO admin_intents VALUES (?,?,?,?,?,?)",
                   (request_id, operator, payload, fingerprint, now + TTL, now))
    return request_id, fingerprint

def load(db, request_id, operator):
    row = db.execute(
        "SELECT operator,payload,digest,expires,created FROM admin_intents WHERE request_id=?",
        (request_id,)).fetchone()
    if row is None or row[0] != operator:
        raise ValueError("intent unavailable")
    owner, payload, fingerprint, expires, created = row
    now = int(time.time())
    if not created <= now < expires or expires - created != TTL:
        raise ValueError("intent expired")
    if not secrets.compare_digest(digest(payload), fingerprint):
        raise ValueError("intent corrupted")
    intent = json.loads(payload)
    check_target(intent)
    if (intent["operator"], intent["request_id"], intent["expires"], intent["created"]) != (owner, request_id, expires, created):
        raise ValueError("intent mismatch")
    return intent, fingerprint


