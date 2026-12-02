"""BTC-only autonomous grants, approved by an operator WebAuthn assertion.

No private signing key is generated. Root provisions public operator credentials,
creates a short-lived review challenge, and imports the browser assertion. The
worker can read the resulting grant but cannot issue, extend or replace it.
Missing/invalid artifacts always leave both authorization and HTTP writes off.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time

RP_ID = "tradingbot.micirql.com"
ORIGIN = "https://tradingbot.micirql.com"
POLICY = dict(symbol="BTCUSD", product_id=84, environment="delta_demo",
              leverage=20, allocation="0.20", legacy_position="preserve_until_flat",
              actions=["entry", "exit", "protect", "amend"], cancel_allowed=False,
              adaptive_sl_tp=True)
GATES = ("execution_acceptance", "account_isolation", "position_recovery", "sizing")
GRANT = Path("/etc/recover-btc-v3/activation.json")
OPERATORS = Path("/etc/recover-btc-v3/operator-passkeys.json")
IDENTITY = Path("/etc/recover-btc-v3/account-evidence.json")


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("invalid_base64url")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def binding_digest(evidence):
    fields=("source","observed_utc","selected_account","btc_id","parent_id","gold_id",
            "btc_margin_mode","gold_margin_mode","independent_ui_membership_observed")
    return digest(dict(binding={k:evidence[k] for k in fields},revoked=evidence.get("binding_revoked",False)))


def review_request(*, revision, account, evidence, now=None, duration=3600,identity_binding_sha256=None):
    now = int(time.time() if now is None else now)
    if (not re.fullmatch(r"[a-f0-9]{40}", revision)
            or duration is not None and (type(duration) is not int or not 60 <= duration <= 86400)):
        raise ValueError("invalid_activation_scope")
    if (identity_binding_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}",identity_binding_sha256)
            or duration is None and identity_binding_sha256 is None):
        raise ValueError("continuous_authorization_requires_identity_binding")
    if set(evidence) != set(GATES) or any(not re.fullmatch(r"[a-f0-9]{64}", v) for v in evidence.values()):
        raise ValueError("acceptance_artifact_hashes_required")
    return dict(version=2, action="activate_btc_v3_demo", revision=revision,
                account_sha256=hashlib.sha256(str(account).encode()).hexdigest(),
                policy=POLICY.copy(), evidence=evidence, nonce=b64(secrets.token_bytes(32)),
                issued_at=now, approval_expires_at=now+300,
                execution_expires_at=now+duration if duration is not None else None,
                lifetime="time_limited" if duration is not None else "until_revoked",
                identity_binding_sha256=identity_binding_sha256)


def challenge(request):
    return hashlib.sha256(b"recover-btc-v3-activation-v1\0" + encoded(request)).digest()


def validate_request(request, *, revision, account, now, approval=False):
    expected = {"version", "action", "revision", "account_sha256", "policy", "evidence", "nonce",
                "issued_at", "approval_expires_at", "execution_expires_at","lifetime","identity_binding_sha256"}
    if (set(request) != expected or request["version"] != 2
            or request["action"] != "activate_btc_v3_demo" or request["revision"] != revision
            or request["account_sha256"] != hashlib.sha256(str(account).encode()).hexdigest()
            or request["policy"] != POLICY or len(unb64(request["nonce"])) != 32):
        raise ValueError("activation_scope_mismatch")
    if set(request["evidence"]) != set(GATES) or any(
            not re.fullmatch(r"[a-f0-9]{64}", v) for v in request["evidence"].values()):
        raise ValueError("invalid_acceptance_artifacts")
    a, b, c = (request[k] for k in ("issued_at", "approval_expires_at", "execution_expires_at"))
    identity=request["identity_binding_sha256"]
    if identity is not None and (not isinstance(identity,str) or not re.fullmatch(r"[a-f0-9]{64}",identity)):
        raise ValueError("invalid_identity_binding")
    continuous=request["lifetime"]=="until_revoked"
    if (type(a) is not int or type(b) is not int or b!=a+300
            or continuous and (c is not None or identity is None)
            or not continuous and (request["lifetime"]!="time_limited" or type(c) is not int or not 60<=c-a<=86400)):
        raise ValueError("invalid_activation_expiry")
    if now<a or approval and now>=b or not approval and not continuous and now>=c:
        raise ValueError("activation_expired")


def verify_assertion(request, assertion, record, counter):
    # Same reviewed library and UV-required verification as Admin V2, with a
    # separate BTC domain challenge. No shared Admin DB or counter is modified.
    from webauthn import verify_authentication_response
    from webauthn.helpers import parse_authentication_credential_json
    credential = parse_authentication_credential_json(assertion)
    if credential.raw_id != unb64(record["id"]) or record.get("enabled") is not True:
        raise ValueError("unrecognized_operator_passkey")
    result = verify_authentication_response(
        credential=credential, expected_challenge=challenge(request),
        expected_rp_id=RP_ID, expected_origin=ORIGIN,
        credential_public_key=unb64(record["public_key"]),
        credential_current_sign_count=counter, require_user_verification=True)
    return result.new_sign_count


def secure_parents(path):
    path = Path(path)
    if not path.is_absolute():
        raise ValueError("absolute_activation_path_required")
    for parent in path.parents:
        st = parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022:
            raise PermissionError("unsafe_activation_directory")


def secure_document(path):
    """Read root-controlled, non-symlink configuration; reject writable parents."""
    path = Path(path)
    secure_parents(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd) as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_mode & 0o022 or st.st_size > 65536:
            raise PermissionError("unsafe_activation_document")
        return json.load(stream)


class ActivationStore:
    """Root-only durable issuance ledger. Passkey assertion and nonce consumed once."""
    def __init__(self, path):
        if os.geteuid() != 0:
            raise PermissionError("root_activation_provisioning_required")
        self.path = Path(path)
        # The production ledger belongs under the already root-controlled /etc
        # directory. Never follow a worker-controlled path as root.
        secure_parents(self.path)
        if self.path.is_symlink():
            raise PermissionError("activation_ledger_symlink")
        self.db = sqlite3.connect(self.path)
        os.chmod(self.path, 0o600)
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS requests (nonce TEXT PRIMARY KEY, payload TEXT NOT NULL, used INTEGER NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS counters (credential TEXT PRIMARY KEY, counter INTEGER NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS grants (nonce TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        self.db.commit()

    def issue(self, request):
        with self.db:
            self.db.execute("INSERT INTO requests VALUES (?,?,0)", (request["nonce"], encoded(request).decode()))

    def approve(self, request, assertion, record, *, revision, account, now=None):
        now = int(time.time() if now is None else now)
        validate_request(request, revision=revision, account=account, now=now, approval=True)
        try:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT payload,used FROM requests WHERE nonce=?", (request["nonce"],)).fetchone()
            if row != (encoded(request).decode(), 0):
                raise ValueError("unissued_changed_or_replayed_activation")
            saved = self.db.execute("SELECT counter FROM counters WHERE credential=?", (record["id"],)).fetchone()
            before = saved[0] if saved else record["sign_count"]
            after = verify_assertion(request, assertion, record, before)
            grant = dict(request=request, assertion=assertion, credential_id=record["id"],
                         counter_before=before, counter_after=after, approved_at=now)
            self.db.execute("UPDATE requests SET used=1 WHERE nonce=?", (request["nonce"],))
            self.db.execute("INSERT OR REPLACE INTO counters VALUES (?,?)", (record["id"], after))
            self.db.execute("INSERT INTO grants VALUES (?,?)", (request["nonce"], encoded(grant).decode()))
            self.db.commit()
            return grant
        except BaseException:
            self.db.rollback()
            raise

    def export(self, nonce):
        row=self.db.execute("SELECT payload FROM grants WHERE nonce=?",(nonce,)).fetchone()
        if row is None:
            raise ValueError("activation_not_approved")
        return json.loads(row[0])

    def authorize_owner(self,request,policy,*,revision,account,now=None):
        """Authenticated owner path; real root ledger claim, no fabricated assertion."""
        from btc_v2_research.demo_owner_authorization import validate
        if os.geteuid()!=0:raise PermissionError('root_owner_authorization_required')
        now=int(time.time() if now is None else now)
        validate_request(request,revision=revision,account=account,now=now,approval=True)
        validate(policy,request,revision=revision,account=account,now=now,
                 machine_id=Path('/etc/machine-id').read_text().strip())
        try:
            self.db.execute('BEGIN IMMEDIATE')
            row=self.db.execute('SELECT payload,used FROM requests WHERE nonce=?',(request['nonce'],)).fetchone()
            if row!=(encoded(request).decode(),0):raise ValueError('unissued_changed_or_replayed_activation')
            grant=dict(version=1,authorization='authenticated_owner',request=request,request_sha256=digest(request),
                       operator=policy['operator'],authorized_at=now,policy_sha256=digest(policy))
            self.db.execute('UPDATE requests SET used=1 WHERE nonce=?',(request['nonce'],))
            self.db.execute('INSERT INTO grants VALUES (?,?)',(request['nonce'],encoded(grant).decode()))
            self.db.commit();return grant
        except BaseException:
            self.db.rollback();raise


class AuthorizationProvider:
    def __init__(self, *, revision, account, clock=time.time, grant_path=GRANT, operators_path=OPERATORS):
        self.revision, self.account, self.clock = revision, str(account), clock
        self.grant_path, self.operators_path = grant_path, operators_path

    def active(self):
        try:
            grant = secure_document(self.grant_path)
            request = grant["request"]
            validate_request(request, revision=self.revision, account=self.account, now=self.clock())
            if request['identity_binding_sha256'] is not None:
                identity=secure_document(IDENTITY)
                if (identity.get('btc_id')!=self.account or identity.get('binding_revoked',False) is not False
                        or binding_digest(identity)!=request['identity_binding_sha256']):return False
            if grant.get('authorization')=='authenticated_owner':
                from btc_v2_research.demo_owner_authorization import approved
                return approved(grant,revision=self.revision,account=self.account,now=self.clock(),
                                read_document=secure_document,machine_id=Path('/etc/machine-id').read_text().strip())
            if not request["issued_at"] <= grant["approved_at"] < request["approval_expires_at"]:
                return False
            records = secure_document(self.operators_path)["credentials"]
            record = next(r for r in records if r["id"] == grant["credential_id"])
            return verify_assertion(request, grant["assertion"], record, grant["counter_before"]) == grant["counter_after"]
        except Exception:
            return False

    def durable_identity(self,evidence):
        try:
            grant=secure_document(self.grant_path)
            return (self.active() and grant['request']['identity_binding_sha256'] is not None
                    and binding_digest(evidence)==grant['request']['identity_binding_sha256'])
        except Exception:return False

    def __call__(self, action, snapshot, transaction):
        try:
            payload = transaction["payload"]
            sizing = snapshot["sizing"]
            return (self.active() and action in POLICY["actions"] and payload["action"] == action
                    and payload["account"] == self.account and payload["product_id"] == 84
                    and transaction["fingerprint"] == digest(payload)
                    and snapshot["binding"].btc_id == self.account
                    and sizing["leverage"] == 20 and sizing["allocation"] == "0.20"
                    and sizing["settlement"] == "USD"
                    and all(snapshot["identity"].get(k) is True for k in (
                        "account_identity_verified", "parent_membership_verified", "gold_main_isolation_verified")))
        except Exception:
            return False


class AuthorizedSender:
    """Revocation/expiry checked again at the actual HTTP boundary."""
    def __init__(self, provider):
        from btc_v2_research.demo_http_executor import DemoHTTPExecutor
        self.provider = provider
        self.sender = DemoHTTPExecutor(enabled=True)

    def send(self, request):
        if not self.provider.active():
            raise PermissionError("activation_absent_or_expired")
        if request.get_method() not in ('POST','PUT'):
            raise PermissionError('unapproved_order_method')
        return self.sender.send(request)


def main():
    """Root provisioning CLI; no exchange credentials or order requests used."""
    import argparse
    import grp
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=("prepare","approve","owner-authorize","export"))
    parser.add_argument("--revision",required=True)
    parser.add_argument("--artifacts",type=Path)
    parser.add_argument("--assertion",type=Path)
    parser.add_argument("--nonce")
    parser.add_argument("--duration",type=int,default=3600)
    parser.add_argument("--continuous",action='store_true',help='Explicitly review autonomous operation until revoked')
    args=parser.parse_args()
    directory=Path("/etc/recover-btc-v3")
    identity=secure_document(directory/"account-evidence.json")
    store=ActivationStore(directory/"activation-ledger.sqlite3")
    try:
        if args.operation=="prepare":
            artifacts={}
            for gate in GATES:
                doc=secure_document(args.artifacts/(gate+".json"))
                if doc.get("passed") is not True or doc.get("revision")!=args.revision:
                    raise ValueError("acceptance_artifact_not_passed_for_revision")
                artifacts[gate]=digest(doc)
            request=review_request(revision=args.revision,account=identity["btc_id"],
                                   evidence=artifacts,duration=None if args.continuous else args.duration,
                                   identity_binding_sha256=binding_digest(identity))
            from btc_v2_research.demo_owner_authorization import POLICY_PATH,validate as validate_owner
            owner_mode=POLICY_PATH.exists()
            if owner_mode:
                validate_owner(secure_document(POLICY_PATH),request,revision=args.revision,account=identity['btc_id'],
                               now=time.time(),machine_id=Path('/etc/machine-id').read_text().strip())
            store.issue(request)
            if owner_mode:
                print(json.dumps(dict(request=request,nonce=request['nonce'],fingerprint=digest(request),
                                      authorization='authenticated_owner',status='ready_to_authorize',transmission_enabled=False)))
                return
            print(json.dumps(dict(request=request,challenge=b64(challenge(request)),rp_id=RP_ID,
                                  origin=ORIGIN,user_verification="required",transmission_enabled=False)))
            return
        if args.operation in ('approve','owner-authorize'):
            row=store.db.execute("SELECT payload FROM requests WHERE nonce=?",(args.nonce,)).fetchone()
            if row is None:raise ValueError("unissued_activation")
            request=json.loads(row[0])
            if args.operation=='owner-authorize':
                from btc_v2_research.demo_owner_authorization import POLICY_PATH
                grant=store.authorize_owner(request,secure_document(POLICY_PATH),revision=args.revision,account=identity['btc_id'])
            else:
                assertion=secure_document(args.assertion)
                record=next(r for r in secure_document(OPERATORS)["credentials"] if r["id"]==assertion["id"])
                grant=store.approve(request,assertion,record,revision=args.revision,account=identity["btc_id"])
        else:
            grant=store.export(args.nonce)
            validate_request(grant["request"],revision=args.revision,account=identity["btc_id"],now=time.time())
        # If a crash occurs after ledger commit, export publishes the SAME grant,
        # never consumes a second assertion or extends its original expiry.
        temporary=directory/(".activation-"+secrets.token_hex(12))
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"wb") as stream:
            stream.write(encoded(grant));stream.flush();os.fsync(stream.fileno())
        os.chown(temporary,0,grp.getgrnam("recoverbtcv3").gr_gid);os.chmod(temporary,0o640)
        os.replace(temporary,GRANT)
        fd=os.open(directory,os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)
        print(json.dumps(dict(status="approved_grant_published",revision=args.revision,
                              expires_at=grant["request"]["execution_expires_at"])))
    finally:
        store.db.close()


if __name__=="__main__":
    main()
