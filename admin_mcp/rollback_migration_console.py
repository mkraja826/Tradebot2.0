"""Interactive console handoff for an independent rollback authorization.

The existing signer creates and signs the request only after its own WebAuthn
approval. This client has no direct access to the signer key or ledger.
It never changes release selection, service configuration or credentials.
"""
import argparse
import json
import os
import pwd
import grp
import sys
from contextlib import contextmanager
from pathlib import Path
import consolidated_host_installer as installer
from approval_rollback_ipc import protected_call,submit
from rollback_migration_binding import verify_response
import vm_release as release

SOCKET="/run/recover-rollback/signer.sock"

@contextmanager
def approval_identity():
    user=pwd.getpwnam("recover-approval")
    signer=pwd.getpwnam("recover-rollback")
    if user.pw_uid in (0,signer.pw_uid) or signer.pw_uid==0:
        raise PermissionError("distinct approval and signer identities required")
    groups=os.getgroups()
    old_gid=os.getegid()
    try:
        os.setgroups([grp.getgrnam("recover-rollback-ipc").gr_gid])
        os.setegid(user.pw_gid)
        os.seteuid(user.pw_uid)
        yield signer.pw_uid
    finally:
        os.seteuid(0)
        os.setegid(old_gid)
        os.setgroups(groups)

def request(p,reviewed,operator):
    with approval_identity() as uid:
        result=protected_call(SOCKET,uid,{"op":"request","operator":operator,
                   "root":str(release.ROOT),"source":reviewed["target"],"target":reviewed["source"]})
    if type(result) is not dict or set(result)!={"request_id","fingerprint"}:
        raise ValueError("invalid signer request")
    rid=installer.require_digest(result["request_id"])
    fp=installer.require_digest(result["fingerprint"])
    installer.atomic_json(p/"rollback-request.json",{"request_id":rid,"fingerprint":fp})
    return {"approval_url":"https://tradingbot.micirql.com/admin/approve?request="+rid,
            "request_id":rid,"status":"awaiting_independent_passkey","execution_effect":"none"}

def issue(p,reviewed,operator):
    record=installer.state_document(p/"rollback-request.json")
    rid=installer.require_digest(record["request_id"])
    fp=installer.require_digest(record["fingerprint"])
    key=release.trusted(release.KEYS/"rollback.pub").read_bytes()
    release_key=release.trusted(release.KEYS/"release.pub").read_bytes()
    if key==release_key:raise PermissionError("independent signer key required")
    with approval_identity() as uid:
        auth,sig=submit(SOCKET,uid,operator,rid,fp,key,str(release.ROOT),
                       reviewed["target"],reviewed["source"],protected=True)
    value={"authorization":auth,"signature":sig.hex()}
    verify_response(value,reviewed,rid,key,release_key)
    path=p/("rollback-"+rid+".json")
    installer.atomic_json(path,value)
    return {"status":"independent_authorization_verified","authorization_file":str(path),
            "expires":auth["expires"],"execution_effect":"none"}

def main():
    installer.root_console()
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=("request","issue"))
    parser.add_argument("--migration-request-id",required=True)
    parser.add_argument("--plan-sha256",required=True)
    args=parser.parse_args()
    with installer.existing_activation_lock():
        p,reviewed,journal=installer.transaction_for(args.migration_request_id)
        if journal["plan_sha256"]!=installer.require_digest(args.plan_sha256) or journal["phase"] in ("committed","recovered"):
            raise PermissionError("exact unresolved migration required")
        if release.active() not in (reviewed["source"],reviewed["target"]):
            raise PermissionError("unexpected selected release")
        cfg,_=installer.config()
        result=(request if args.operation=="request" else issue)(p,reviewed,cfg["operator"])
    print(json.dumps(result,sort_keys=True))

if __name__=="__main__":main()
