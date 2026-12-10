"""Gold backend request boundary. No production adapter or daemon is installed.

The host controller has already persisted its authenticated one-shot claim.
A separately reviewed adapter must derive state and hold a writer/control
boundary through the final recheck and effect. No caller-supplied proof flags.
"""
import json
import hashlib
import socket
import sqlite3
import struct
import time
from pathlib import Path
from contextlib import closing
from gold_control_client import CHECKS,MUTATIONS,EFFECTS,binding,hex_value,unique
from vm_release import trusted

HOST_LEDGER=Path("/var/lib/recover-admin-host/receipts.sqlite")

def canonical(data):
    return json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(data):
    return hashlib.sha256(canonical(data)).hexdigest()

def verify_host_claim(request_id,fingerprint,action,arguments,*,ledger=HOST_LEDGER,clock=time.time):
    # The root host ledger records the exact approved arguments AFTER its
    # independent authorization check. Legacy rows lack that binding and
    # must not be treated as authority for Gold operations.
    from admin_operation_spec import digest as approved_digest,validate
    hex_value(request_id,64);hex_value(fingerprint,64)
    if action not in MUTATIONS:return False
    validate(action,arguments)
    wanted=approved_digest(dict(operation=action,arguments=arguments))
    path=trusted(Path(ledger))
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        fields={r[1] for r in db.execute("PRAGMA table_info(claims)")}
        if not {"request_id","fingerprint","operator","operation","claimed_at","result","completed_at","arguments_digest"}<=fields:
            return False
        row=db.execute("SELECT fingerprint,operation,claimed_at,result,completed_at,operator,arguments_digest FROM claims WHERE request_id=?",
                       (request_id,)).fetchone()
    return bool(row and row[0]==fingerprint and row[1]==action and type(row[2]) is int
                and 0<=int(clock())-row[2]<=120 and row[3] is None and row[4] is None
                and isinstance(row[5],str) and row[5] and row[6]==wanted)

class Backend:
    def __init__(self,adapter,ledger,*,claim=verify_host_claim,clock=time.time):
        self.adapter=adapter;self.ledger=Path(ledger);self.claim=claim;self.clock=clock

    def initialize(self):
        # Provision only a dedicated backend ledger, never a trading journal.
        with closing(sqlite3.connect(self.ledger)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS gold_control_claims(request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, action TEXT NOT NULL, binding TEXT NOT NULL, claimed_at INTEGER NOT NULL, result TEXT)")
            db.commit()

    def observation(self,expected):
        raw=self.adapter.observe(dict(expected))
        if type(raw) is not dict or set(raw)!={"checks","evidence_digest"}:
            raise ValueError("invalid adapter observation")
        checks=raw["checks"]
        if type(checks) is not dict or set(checks)!=set(CHECKS[expected["action"]]) or any(type(v) is not bool for v in checks.values()):
            raise ValueError("invalid adapter checks")
        hex_value(raw["evidence_digest"],64)
        return dict(expected,observed_at=int(self.clock()),state_digest=digest(dict(expected,**raw)),
                    checks=checks,operation_authorized=False,execution_effect="none")

    def dispatch(self,request,*,peer_uid):
        if peer_uid!=0:raise PermissionError("root host controller required")
        if type(request) is not dict:raise ValueError("invalid request")
        method=request.get("method");action=request.get("action")
        if method not in ("observe","plan","execute"):raise ValueError("invalid method")
        expected=binding(action,request.get("commit_sha"),request.get("manifest_sha256"))
        fields=set(expected)|{"method"}
        if method!="observe":fields.add("state_digest")
        if method=="execute":fields|={"request_id","fingerprint"}
        if set(request)!=fields or any(request[k]!=v for k,v in expected.items()):
            raise ValueError("invalid request scope")
        if method=="observe":return self.observation(expected)
        if action not in MUTATIONS:raise ValueError("read-only action")
        state=hex_value(request["state_digest"],64)
        if method=="plan":
            obs=self.observation(expected)
            if state!=obs["state_digest"] or not all(obs["checks"].values()):raise PermissionError("state or prerequisites changed")
            return obs
        rid=hex_value(request["request_id"],64);fp=hex_value(request["fingerprint"],64)
        arguments={k:request[k] for k in ("commit_sha","manifest_sha256","state_digest")}
        if not self.claim(rid,fp,action,arguments):raise PermissionError("host claim unavailable")
        # Adapter must hold a shared protocol's exclusive execution boundary;
        # in production this must cover the actual Gold writer and broker state.
        with self.adapter.exclusive(expected):
            obs=self.observation(expected)
            if state!=obs["state_digest"] or not all(obs["checks"].values()) or not self.claim(rid,fp,action,arguments):
                raise PermissionError("final state or claim changed")
            with closing(sqlite3.connect(self.ledger,timeout=2)) as db:
                db.execute("PRAGMA synchronous=FULL")
                with db:
                    db.execute("INSERT INTO gold_control_claims VALUES(?,?,?,?,?,NULL)",
                               (rid,fp,action,digest(request),int(self.clock())))
                # Never retry an effect after an uncertain outcome.
                # The adapter is responsible for actual independently checked postconditions.
                post=self.adapter.apply(dict(expected),state_digest=state,request_id=rid,fingerprint=fp)
                if type(post) is not dict or post!={"execution_effect":EFFECTS[action],"postcondition_verified":True}:
                    raise RuntimeError("effect outcome unknown; do not replay")
                result=dict(expected,state_digest=state,request_id=rid,fingerprint=fp,status="succeeded",**post)
                with db:db.execute("UPDATE gold_control_claims SET result=? WHERE request_id=?",(canonical(result).decode(),rid))
                return result

def serve_one(sock,backend):
    """Bounded local transport. Caller owns protected socket provisioning."""
    try:
        peer=struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))[1]
        if peer!=0:raise PermissionError("wrong peer")
        sock.settimeout(5)
        with sock.makefile("rb") as f:raw=f.readline(8193)
        if len(raw)>8192 or not raw.endswith(b"\n"):raise ValueError("invalid frame")
        request=json.loads(raw,object_pairs_hook=unique)
        response=backend.dispatch(request,peer_uid=peer)
    except Exception:
        response={"error":"denied_or_outcome_unconfirmed"}
    sock.sendall(canonical(response)+b"\n")
