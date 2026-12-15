"""Durable shell job receipts. The caller authenticates and protects the directory.

No command output, scripts or credentials belong in this database. A committed
claim precedes dispatch; uncertain dispatch is never converted to retry permission.
"""
from contextlib import closing
import re
import sqlite3
import time

TERMINAL = {'succeeded', 'failed', 'cancelled', 'timed_out', 'interrupted', 'unknown'}
ID = re.compile(r'[0-9a-f]{32}\Z')
HASH = re.compile(r'[0-9a-f]{64}\Z')


class Ledger:
    def __init__(self, path, clock=time.time):
        self.path, self.clock = str(path), clock

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        db.execute('PRAGMA foreign_keys=ON')
        return db

    def initialize(self):
        with closing(self.connect()) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS shell_jobs (
                job_id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
                fingerprint TEXT NOT NULL, operator TEXT NOT NULL,
                spec_digest TEXT NOT NULL, identity TEXT NOT NULL,
                target_digest TEXT NOT NULL, status TEXT NOT NULL,
                claimed_at INTEGER NOT NULL, started_at INTEGER,
                completed_at INTEGER, exit_code INTEGER, reason TEXT,
                cancel_requested_at INTEGER)''')

    def claim(self, job_id, request_id, fingerprint, operator, spec_digest, identity, target_digest):
        if (not ID.fullmatch(job_id) or any(not HASH.fullmatch(v) for v in
                (request_id, fingerprint, spec_digest, target_digest)) or
                type(operator) is not str or not 1 <= len(operator) <= 256 or
                identity not in ('root', 'user')):
            raise ValueError('invalid shell claim binding')
        with closing(self.connect()) as db, db:
            # Both identities are unique even if a caller chooses another job ID
            # after losing the original dispatch reply.
            db.execute('''INSERT INTO shell_jobs
                (job_id,request_id,fingerprint,operator,spec_digest,identity,target_digest,status,claimed_at)
                VALUES (?,?,?,?,?,?,?,'queued',?)''',
                (job_id,request_id,fingerprint,operator,spec_digest,identity,target_digest,int(self.clock())))
        return self.status(job_id, operator)

    def status(self, job_id, operator):
        if not isinstance(job_id, str) or not ID.fullmatch(job_id):
            raise ValueError('invalid shell job identity')
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM shell_jobs WHERE job_id=? AND operator=?', (job_id,operator)).fetchone()
        if row is None:
            raise PermissionError('shell job unavailable')
        result = dict(row)
        result.update(receipt_recorded=True, execution_effect='shell_job_claimed',
                      completion_verified=result['status'] in ('succeeded','failed'),
                      unit='recover-admin-shell-'+job_id+'.service')
        if result['started_at'] is not None:
            result['execution_effect'] = 'shell_process_started'
        if result['status'] == 'unknown':
            result['execution_effect'] = 'unknown'
        return result

    def start(self, job_id, operator, spec_digest):
        with closing(self.connect()) as db, db:
            count = db.execute("UPDATE shell_jobs SET status='running',started_at=? "
                "WHERE job_id=? AND operator=? AND spec_digest=? AND status='queued' AND cancel_requested_at IS NULL",
                (int(self.clock()),job_id,operator,spec_digest)).rowcount
            if count != 1:
                raise PermissionError('shell job already started or cancelled')

    def request_cancel(self, job_id, operator, spec_digest):
        with closing(self.connect()) as db, db:
            count = db.execute('UPDATE shell_jobs SET cancel_requested_at=? '
                "WHERE job_id=? AND operator=? AND spec_digest=? AND status IN ('queued','running') AND cancel_requested_at IS NULL",
                (int(self.clock()),job_id,operator,spec_digest)).rowcount
            if count != 1:
                raise PermissionError('shell cancellation unavailable')

    def finish(self, job_id, operator, status, exit_code=None, reason=None):
        if (status not in TERMINAL or type(reason) not in (str,type(None)) or
                reason is not None and not re.fullmatch(r'[a-z_]{1,64}', reason) or
                exit_code is not None and (type(exit_code) is not int or not -255 <= exit_code <= 255) or
                status == 'succeeded' and exit_code != 0 or
                status == 'failed' and (exit_code is None or exit_code == 0)):
            raise ValueError('invalid shell completion evidence')
        with closing(self.connect()) as db, db:
            count = db.execute('UPDATE shell_jobs SET status=?,exit_code=?,reason=?,completed_at=? '
                "WHERE job_id=? AND operator=? AND status IN ('queued','running')",
                (status,exit_code,reason,int(self.clock()),job_id,operator)).rowcount
            if count != 1:
                raise PermissionError('shell receipt already terminal or unavailable')
        return self.status(job_id,operator)

    def history(self, operator, before=None, limit=20):
        if type(limit) is not int or not 1 <= limit <= 20 or before is not None and (type(before) is not str or not ID.fullmatch(before)):
            raise ValueError('bounded shell history required')
        with closing(self.connect()) as db:
            rows = db.execute('SELECT job_id FROM shell_jobs WHERE operator=? AND (? IS NULL OR job_id<?) '
                'ORDER BY job_id DESC LIMIT ?', (operator,before,before,limit)).fetchall()
        return dict(records=[self.status(row[0],operator) for row in rows],
                    next_cursor=rows[-1][0] if len(rows)==limit else None)
