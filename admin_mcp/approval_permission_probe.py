"""Run as each intended service identity, never as root."""
import os

def verify_access(expected_uid, rules):
    if expected_uid<=0 or os.geteuid()!=expected_uid:
        raise PermissionError("wrong probe identity")
    for path,mode,expected in rules:
        if os.access(path,mode,effective_ids=True)!=expected:
            raise PermissionError("unexpected effective access: "+str(path))
