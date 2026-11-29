"""Fixture-only release activation; never installs system services or touches live state."""
import argparse
import json
import os
import re
from approval_activation_guard import activation_lock,sync_directory,check_pin,protected_read
from approval_signed_release import verify
from approval_activation_reconcile import durable_release
from approval_rollback_authorization import consume
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

def activate(root,commit,manifest,*,signature,public_key,rollback_from=None,authorization=None,authorization_signature=None,upgrade_claim=None):
    root=Path(root).resolve()
    if not (root/"ISOLATED_TEST_ONLY").is_file() or not root.is_relative_to(Path("/tmp")):
        raise ValueError("isolated temporary root required")
    if not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("invalid commit")
    with activation_lock(root):
        _activate_locked(root,commit,manifest,signature,public_key,rollback_from,authorization,authorization_signature,upgrade_claim)

def _activate_locked(root,commit,manifest,signature,public_key,rollback_from,authorization,authorization_signature,upgrade_claim=None):
    check_pin(public_key,protected_read(root,"trusted-release.sha256").decode("ascii").strip())
    target=root/"releases"/commit
    if (root/"releases").is_symlink(): raise ValueError("symlink release parent")
    verify(target,commit,manifest,signature,public_key,root/"retention.sqlite")
    durable_release(target)
    active=root/"active"
    if rollback_from is not None:
        if not active.is_symlink() or os.readlink(active)!="releases/"+rollback_from:
            raise ValueError("active release mismatch")
        rollback_plan(rollback_from,commit,schema_compatible=True)
        rollback_key=protected_read(root,"trusted-rollback.pub")
        if rollback_key==public_key: raise PermissionError("separate rollback key required")
        consume(root,rollback_from,commit,authorization,authorization_signature,rollback_key)
    elif upgrade_claim is not None:
        source,claim=upgrade_claim
        if not re.fullmatch("[0-9a-f]{40}",source) or source==commit or not active.is_symlink() or os.readlink(active)!="releases/"+source:
            raise ValueError("upgrade source mismatch")
        claim()
    elif active.exists() or active.is_symlink():
        raise ValueError("initial install only")
    temporary=root/".active-next"
    if temporary.is_symlink(): temporary.unlink()
    temporary.symlink_to("releases/"+commit)
    os.replace(temporary,active)
    sync_directory(root)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("commit")
    parser.add_argument("manifest")
    parser.add_argument("--signature",required=True)
    parser.add_argument("--public-key",required=True)
    parser.add_argument("--rollback-from")
    parser.add_argument("--authorization")
    parser.add_argument("--authorization-signature")
    args=parser.parse_args()
    activate(args.root,args.commit,json.loads(Path(args.manifest).read_text()),signature=Path(args.signature).read_bytes(),public_key=Path(args.public_key).read_bytes(),rollback_from=args.rollback_from,authorization=json.loads(Path(args.authorization).read_text()) if args.authorization else None,authorization_signature=Path(args.authorization_signature).read_bytes() if args.authorization_signature else None)
if __name__=="__main__":
    main()
