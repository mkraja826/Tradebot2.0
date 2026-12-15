"""Cooperative stopped-runtime boundary for Gold demo maintenance.

This is not a stop command, broker authorization or proof against an
uncooperative external writer. Never use a successful check as a proof of
logical journal consistency. The existing account lock must remain held.
"""
import fcntl
import os
import re
import stat
import time
import json
import hashlib
from pathlib import Path
from contextlib import contextmanager
from gold_release_switch import unit_state,stopped,systemctl
from gold_maintenance_checkpoint import SOURCE,JOURNALS,validate_source

LOCK_ROOT=Path("/var/lib/recover-trading/gold-v2-locks")

def writable_handles(source,proc=Path("/proc"),*,names=JOURNALS):
    ids={(s.st_dev,s.st_ino) for s in ((source/n).stat() for n in names)}
    for p in proc.iterdir():
        if not p.name.isdigit():continue
        try:
            for fd in (p/"fd").iterdir():
                try:
                    s=fd.stat()
                    if (s.st_dev,s.st_ino) not in ids:continue
                    flags=[l.split()[1] for l in (p/"fdinfo"/fd.name).read_text().splitlines() if l.startswith("flags:")]
                    if len(flags)!=1:raise PermissionError("unknown journal handle mode")
                    if int(flags[0],8)&os.O_ACCMODE!=os.O_RDONLY:return True
                except FileNotFoundError:continue
        except FileNotFoundError:continue
    return False

def flat_evidence(raw,clock):
    if type(raw) is not dict:return False
    at=raw.get("observed_at")
    before=raw.get('outstanding_episodes');after=raw.get('outstanding_episodes_after_read')
    lifecycle=(type(before) is int and type(after) is int and before==after
        and ((before==1 and raw.get('recovery_replay_status') in ('closed','terminal_no_fill'))
             or (before==0 and raw.get('recovery_replay_status')=='no_outstanding_episodes')))
    return (raw.get("symbol")=="XAUTUSD" and raw.get("environment")=="demo"
            and raw.get("journal_read_only") is True and raw.get("broker_requests")=="GET only"
            and raw.get("operation_authorized") is False and raw.get("execution_effect")=="none"
            and raw.get("demo_identity_verified") is True
            and type(at) is int and 0<=int(clock())-at<=30
            and raw.get("broker_snapshot_unchanged") is True and raw.get("active_orders_complete") is True
            and raw.get("position_state")=="flat" and raw.get("bracket_state")=="no_orders_observed"
            and type(raw.get("unresolved_order_count")) is int and raw["unresolved_order_count"]==0
            and type(raw.get("pending_management_count")) is int and raw["pending_management_count"]==0
            and lifecycle and raw.get("complete_fill_history") is True)

def current_flat_evidence(raw,clock):
    """Current authenticated exposure only; never asserts historical reconciliation."""
    if type(raw) is not dict:return False
    at=raw.get("observed_at")
    before=raw.get("outstanding_episodes");after=raw.get("outstanding_episodes_after_read")
    return (raw.get("symbol")=="XAUTUSD" and raw.get("environment")=="demo"
            and raw.get("journal_read_only") is True and raw.get("broker_requests")=="GET only"
            and raw.get("operation_authorized") is False and raw.get("execution_effect")=="none"
            and raw.get("demo_identity_verified") is True
            and type(at) is int and 0<=int(clock())-at<=30
            and raw.get("broker_snapshot_unchanged") is True and raw.get("active_orders_complete") is True
            and raw.get("position_state")=="flat" and raw.get("bracket_state")=="no_orders_observed"
            and type(raw.get("unresolved_order_count")) is int and raw["unresolved_order_count"]==0
            and type(raw.get("pending_management_count")) is int and raw["pending_management_count"]==0
            and type(before) is int and type(after) is int and before==after and 0<=before<=1
            and raw.get("historical_replay_skipped") is True
            and raw.get("journal_reconciliation_verified") is False
            and raw.get("complete_fill_history") is False)

@contextmanager
def maintenance(*,account,owner,probe,source=SOURCE,locks=LOCK_ROOT,
                call=systemctl,scan=writable_handles,clock=time.time,evidence_check=flat_evidence):
    if type(account) is not str or not re.fullmatch("[1-9][0-9]*",account):
        raise ValueError("exact account required")
    if type(owner) is not int or owner<0:raise ValueError("service owner required")
    source=Path(source);locks=Path(locks)
    if locks.resolve()!=locks:raise PermissionError("canonical lock directory required")
    d=locks.lstat()
    if not stat.S_ISDIR(d.st_mode) or d.st_uid!=owner or d.st_mode&0o077:
        raise PermissionError("existing private lock directory required")
    if not stopped(unit_state(call)):raise PermissionError("stopped service required")
    path=locks/("gold-"+account+".lock")
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        s=os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=owner or s.st_nlink!=1 or s.st_mode&0o022:
            raise PermissionError("existing single-link owner lock required")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        def local_check():
            current=path.lstat()
            if (current.st_dev,current.st_ino,current.st_nlink)!=(s.st_dev,s.st_ino,1):
                raise PermissionError("owner lock inode changed")
            if not stopped(unit_state(call)):return False
            validate_source(source,owner)
            if scan(source):return False
            return True
        def recheck(*,force=False):
            previous=recheck.evidence
            recheck.evidence=None
            if local_check() is not True:return False
            # Reuse only a still-fresh authenticated proof inside THIS held
            # stopped-owner-lock context. Never reuse across acquisition or
            # skip the local writer/service/inode checks. Final callers can
            # explicitly require a new independent broker observation.
            evidence=previous if not force and evidence_check(previous,clock) else probe()
            if not evidence_check(evidence,clock):return False
            if evidence.get('account_identity_sha256')!=hashlib.sha256(account.encode()).hexdigest():return False
            if local_check() is not True:return False
            recheck.evidence=json.loads(json.dumps(evidence,allow_nan=False))
            return True
        recheck.local_check=local_check
        recheck.fresh=lambda:recheck(force=True)
        recheck.evidence=None
        if recheck() is not True:raise PermissionError("maintenance prerequisites unverified")
        yield recheck
    finally:os.close(fd)
