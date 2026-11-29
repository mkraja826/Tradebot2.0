"""Offline collector entrypoint, intended for a dedicated OS identity."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import approval_audit_export
import approval_audit_chain

def main():
    key=Path("/etc/recover-audit/key").read_bytes()
    with closing(sqlite3.connect("file:/var/lib/recover-approval/isolated.sqlite?mode=ro",uri=True)) as db:
        payload,digest=approval_audit_export.snapshot(db)
    approval_audit_chain.append("/var/lib/recover-audit/archive.jsonl",key,{"digest":digest,"data":json.loads(payload)})

if __name__=="__main__":
    main()
