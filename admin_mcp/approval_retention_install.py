"""Fixture-only release activation; never installs system services or touches live state."""
import argparse
import json
import os
import re
from pathlib import Path
from approval_retention_release import verify_release,rollback_plan

def activate(root,commit,manifest,*,rollback_from=None):
    root=Path(root).resolve()
    if not (root/"ISOLATED_TEST_ONLY").is_file() or not root.is_relative_to(Path("/tmp")):
        raise ValueError("isolated temporary root required")
    if not re.fullmatch("[0-9a-f]{40}",commit):
        raise ValueError("invalid commit")
    target=root/"releases"/commit
    verify_release(target,manifest)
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

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("root")
    parser.add_argument("commit")
    parser.add_argument("manifest")
    parser.add_argument("--rollback-from")
    args=parser.parse_args()
    activate(args.root,args.commit,json.loads(Path(args.manifest).read_text()),rollback_from=args.rollback_from)
if __name__=="__main__":
    main()
