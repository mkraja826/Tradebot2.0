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
from contextlib import closing,contextmanager
from gold_control_client import CHECKS,MUTATIONS,EFFECTS,binding,hex_value,unique
from vm_release import trusted

HOST_LEDGER=Path("/var/lib/recover-admin-host/receipts.sqlite")


def verified_checkpoint(ledger,destination,source,commit,manifest,*,trust=trusted,require_source_match=True):
    """Verify the last durable checkpoint receipt without re-copying its data.

    The receipt pins the manifest hash; the manifest pins source and copied
    file identities recorded after independent hashing, fsync and quick_check.
    All retained files must still be protected and unchanged. This grants no
    restoration authority and never treats an incomplete claim as success.
    """
    from gold_maintenance_checkpoint import identity,JOURNALS
    from gold_release_registry import bounded,decode,sha
    path=trust(Path(ledger))
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
        db.execute('PRAGMA query_only=ON')
        row=db.execute("SELECT request_id,fingerprint,result FROM gold_control_claims WHERE action='gold_checkpoint' ORDER BY claimed_at DESC,rowid DESC LIMIT 1").fetchone()
    if not row or row[2] is None:raise PermissionError('last checkpoint outcome unverified')
    rid=hex_value(row[0],64);fp=hex_value(row[1],64);receipt=decode(row[2])
    expected=dict(binding('gold_checkpoint',commit,manifest),request_id=rid,fingerprint=fp,
                  status='succeeded',execution_effect=EFFECTS['gold_checkpoint'],postcondition_verified=True)
    if (type(receipt) is not dict or set(receipt)!=set(expected)|{'state_digest','checkpoint_manifest_sha256'}
            or any(type(receipt.get(k)) is not type(v) or receipt[k]!=v for k,v in expected.items())):
        raise PermissionError('checkpoint receipt mismatch')
    hex_value(receipt['state_digest'],64)
    wanted=hex_value(receipt.get('checkpoint_manifest_sha256'),64)
    root=Path(destination)/rid;raw=bounded(root/'manifest.json',65536,trust)
    if sha(raw)!=wanted:raise PermissionError('checkpoint manifest changed')
    doc=decode(raw)
    scope=dict(version=1,symbol='XAUTUSD',environment='demo',request_id=rid,commit_sha=commit,
        manifest_sha256=manifest,source_unchanged=True,integrity_verified=True,
        restoration_authorized=False,deployment_authorized=False,
        logical_cross_database_consistency_verified=False)
    if type(doc) is not dict or any(type(doc.get(k)) is not type(v) or doc[k]!=v for k,v in scope.items()):
        raise PermissionError('checkpoint scope mismatch')
    for field in ('source_identity','checkpoint_identity'):
        if type(doc.get(field)) is not dict or set(doc[field])!=set(JOURNALS):
            raise ValueError('checkpoint identities unavailable')
    files=doc.get('files')
    if (type(files) is not list or len(files)!=len(JOURNALS) or any(type(r) is not dict for r in files)
            or {r.get('file') for r in files}!=set(JOURNALS)):
        raise ValueError('checkpoint inventory mismatch')
    for item in files:
        name=item['file'];hex_value(item.get('sha256'),64)
        copied=trust(root/name)
        if (type(item.get('bytes')) is not int or item['bytes']<0
                or copied.stat().st_size!=item['bytes']
                or list(identity(copied))!=doc['checkpoint_identity'][name]):
            raise PermissionError('checkpoint file changed')
    same=all(list(identity(Path(source)/n))==doc['source_identity'][n] for n in JOURNALS)
    if require_source_match and not same:raise PermissionError('source changed after checkpoint')
    return dict(checkpoint_request_id=rid,checkpoint_manifest_sha256=wanted,
                source_unchanged=same,integrity_verified=True,restoration_authorized=False)


class MaintenanceAdapter:
    """Existing stopped-runtime checkpoint path, composed into Backend.

    The provisioner supplies the existing authenticated GET-only probe and
    maintenance context. No transport input can select an account, path,
    command or verification flag. Other effects stay denied until their
    reviewed operational components are integrated.
    """
    def __init__(self,commit,manifest,*,account,owner,maintenance,source=None,destination=None,clock=time.time):
        from gold_maintenance_checkpoint import SOURCE,DESTINATION
        self.commit=hex_value(commit,40);self.manifest=hex_value(manifest,64)
        if type(account) is not str or not account.isascii() or not account.isdigit() or account.startswith('0'):
            raise ValueError('exact account required')
        if type(owner) is not int or owner<0:raise ValueError('journal owner required')
        self.account=account;self.owner=owner;self.maintenance=maintenance
        self.source=Path(SOURCE if source is None else source)
        self.destination=Path(DESTINATION if destination is None else destination)
        self.clock=clock;self.guard=None

    def scope(self,expected):
        if expected!=binding(expected.get('action'),self.commit,self.manifest):
            raise PermissionError('unprovisioned Gold release')

    def journals(self):
        """Structural ownership/linkage; never claim an episode was repaired."""
        from gold_maintenance_checkpoint import validate_source,identity,JOURNALS
        validate_source(self.source,self.owner)
        with closing(sqlite3.connect((self.source/'episodes.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)) as ep, closing(sqlite3.connect((self.source/'orders.sqlite').as_uri()+'?mode=ro',uri=True,timeout=1)) as orders:
            for db in (ep,orders):
                db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
                if db.execute('SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1').fetchall()!=[(self.account,)]:
                    raise PermissionError('journal ownership mismatch')
            if ep.execute('SELECT 1 FROM gold_v2_episode_observations o LEFT JOIN gold_v2_episodes e ON e.client_id=o.client_id WHERE e.client_id IS NULL LIMIT 1').fetchone():
                raise ValueError('orphan episode observation')
            rows=ep.execute('SELECT client_id,seed FROM gold_v2_episodes LIMIT 10001').fetchall()
            if not 1<=len(rows)<=10000:raise ValueError('bounded owned history required')
            for cid,raw in rows:
                seed=json.loads(raw)
                if seed.get('account_id')!=self.account or seed.get('client_id')!=cid or seed.get('symbol')!='XAUTUSD':
                    raise PermissionError('episode scope mismatch')
                row=orders.execute('SELECT symbol,status,detail FROM orders WHERE client_id=?',(cid,)).fetchone()
                if not row or row[:2]!=('XAUTUSD','acknowledged') or json.loads(row[2]).get('id') is None:
                    raise ValueError('entry journal linkage unavailable')
        return {n:identity(self.source/n) for n in JOURNALS}

    @contextmanager
    def held(self):
        if self.guard is not None:
            yield self.guard
        else:
            with self.maintenance() as guard:
                yield guard

    def observe(self,expected):
        from gold_maintenance_boundary import flat_evidence
        self.scope(expected)
        if expected['action']!='gold_checkpoint':raise PermissionError('effect integration incomplete')
        with self.held() as guard:
            # The maintenance context already obtained a fresh authenticated
            # observation while holding the real owner lock. Reuse that exact
            # proof for this observation, not a second/fourth history fetch.
            before=self.journals();raw=getattr(guard,'evidence',None)
            if not flat_evidence(raw,self.clock):raise PermissionError('authenticated terminal evidence required')
            evidence=hex_value(raw.get('broker_evidence_digest'),64)
            local=getattr(guard,'local_check',None)
            if (before!=self.journals() or not callable(local) or local() is not True
                    or not flat_evidence(raw,self.clock)):
                raise PermissionError('journal state changed')
            return dict(checks={k:True for k in CHECKS['gold_checkpoint']},
                        evidence_digest=digest(dict(journals=before,broker_evidence=evidence,
                            account=self.account,commit=self.commit,manifest=self.manifest)))

    @contextmanager
    def exclusive(self,expected):
        self.scope(expected)
        if expected['action']!='gold_checkpoint' or self.guard is not None:
            raise PermissionError('unsupported or nested effect')
        with self.maintenance() as guard:
            self.guard=guard
            try:yield
            finally:self.guard=None

    def apply(self,expected,*,state_digest,request_id,fingerprint):
        from gold_maintenance_checkpoint import checkpoint
        self.scope(expected);hex_value(state_digest,64);hex_value(fingerprint,64)
        if expected['action']!='gold_checkpoint' or self.guard is None:
            raise PermissionError('held checkpoint boundary required')
        result=checkpoint(request_id=request_id,commit_sha=self.commit,manifest_sha256=self.manifest,
            maintenance=self.held,account=self.account,owner=self.owner,source=self.source,destination=self.destination)
        if result.get('integrity_verified') is not True or result.get('checkpoint_id')!=request_id:
            raise RuntimeError('checkpoint outcome unconfirmed')
        return dict(execution_effect=EFFECTS['gold_checkpoint'],postcondition_verified=True,
                    checkpoint_manifest_sha256=hex_value(result.get('checkpoint_manifest_sha256'),64))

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
                fields={'execution_effect','postcondition_verified'}
                if action=='gold_checkpoint':fields.add('checkpoint_manifest_sha256')
                if (type(post) is not dict or set(post)!=fields or post['execution_effect']!=EFFECTS[action]
                        or post['postcondition_verified'] is not True):
                    raise RuntimeError("effect outcome unknown; do not replay")
                if action=='gold_checkpoint':hex_value(post['checkpoint_manifest_sha256'],64)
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
