"""Fixture-only release activation; never installs system services or touches live state."""
import argparse
import json
import os
import re
from approval_activation_guard import activation_lock,sync_directory
from approval_signed_release import verify
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

def activate(root,commit,manifest,*,signature,public_key,rollback_from=None):
    root=Path(root).resolve()
    if not (root/"ISOLATED_TEST_ONLY").is_file() or not root.is_relative_to(Path("/tmp")):
        raise ValueError("isolated temporary root required")
    if not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("invalid commit")
    with activation_lock(root):
        _activate_locked(root,commit,manifest,signature,public_key,rollback_from)

def _activate_locked(root,commit,manifest,signature,public_key,rollback_from):
    target=root/"releases"/commit
    if (root/"releases").is_symlink(): raise ValueError("symlink release parent")
    verify(target,commit,manifest,signature,public_key,root/"retention.sqlite")
    active=root/"active"
    if rollback_from is not None:
        if not active.is_symlink() or os.readlink(active)!="releases/"+rollback_from:
            raise ValueError("active release mismatch")
        rollback_plan(rollback_from,commit,schema_compatible=True)
    elif active.exists() or active.is_symlink():
        raise ValueError("initial install only")
    temporary=root/".active-next"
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
    args=parser.parse_args()
    activate(args.root,args.commit,json.loads(Path(args.manifest).read_text()),signature=Path(args.signature).read_bytes(),public_key=Path(args.public_key).read_bytes(),rollback_from=args.rollback_from)
if __name__=="__main__":
    main()
