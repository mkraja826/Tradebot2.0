"""Offline collector entrypoint, intended for a dedicated OS identity."""
import json
import fcntl
from approval_audit_checkpoint import verify_checkpoint
from approval_checkpoint_retention import load
import sqlite3
from contextlib import closing
from pathlib import Path
import approval_audit_export
import approval_audit_chain

def main():
    key=Path("/etc/recover-audit/key").read_bytes()
    checkpoint,signature=load("/var/lib/recover-checkpoint/latest.json")
    with open("/var/lib/recover-audit/archive.jsonl","rb") as stream:
        fcntl.flock(stream,fcntl.LOCK_SH)
        verify_checkpoint(stream,key,"isolated",checkpoint,signature,Path("/etc/recover-audit/checkpoint.pub").read_bytes())
    with closing(sqlite3.connect("file:/var/lib/recover-approval/isolated.sqlite?mode=ro",uri=True)) as db:
        payload,digest=approval_audit_export.snapshot(db)
    approval_audit_chain.append("/var/lib/recover-audit/archive.jsonl",key,{"digest":digest,"data":json.loads(payload)})

if __name__=="__main__":
    main()
