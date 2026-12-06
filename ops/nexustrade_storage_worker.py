#!/usr/bin/env python3
"""One-purpose package-cache maintenance worker. No shell or trading access."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat
import time

BASE = Path('/var/lib/nexustrade-maintenance')
ROOTS = (Path('/root/.cache/pip'), Path('/var/cache/apt/archives'))
MIN_AGE = 7 * 86400
MAX_FILES = 5000

def atomic(path, value, gid=None):
    tmp = path.with_name('.' + path.name + '.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, sort_keys=True, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
            if gid is not None:
                os.fchown(stream.fileno(), 0, gid)
                os.fchmod(stream.fileno(), 0o640)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()

def regular(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
        raise ValueError('regular unlinked cache file required')
    return s

def identity(s):
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_uid, s.st_mode]

def safe_file(root, relative):
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or any(p in ('.', '..') for p in parts):
        raise ValueError('invalid cache path')
    # All production roots and parent chains are root-owned, not dashboard-writable.
    for parent in [root, *root.parents]:
        s = parent.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022:
            raise ValueError('untrusted cache root')
    p = root
    for part in parts[:-1]:
        p = p / part
        s = p.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or s.st_mode & 0o022:
            raise ValueError('untrusted cache directory')
    return p / parts[-1]

def inventory(now, roots=ROOTS):
    items = []
    visited = 0
    for index, root in enumerate(roots):
        if not root.exists():
            continue
        safe_file(root, 'probe')
        for parent, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(parent) / d).is_symlink())
            for name in sorted(files):
                visited += 1
                if visited > 20000 or len(items) >= MAX_FILES:
                    raise ValueError('cache exceeds bounded scan limit')
                p = Path(parent) / name
                if index == 1 and p.suffix != '.deb':
                    continue
                relative = str(p.relative_to(root))
                try:
                    p = safe_file(root, relative)
                    s = regular(p)
                except (OSError, ValueError):
                    continue
                if s.st_uid == 0 and now - s.st_mtime >= MIN_AGE and now - s.st_ctime >= MIN_AGE:
                    items.append({'root': index, 'relative': relative, 'identity': identity(s), 'bytes': s.st_blocks * 512})
    return items

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def make_plan(now, roots=ROOTS):
    items = inventory(now, roots)
    private = {'created': now, 'expires': now + 600, 'items': items, 'state': 'ready'}
    private['fingerprint'] = digest(private)
    groups = [{'label': 'Old pip download cache' if i == 0 else 'Old apt package cache',
               'directory': str(root), 'files': sum(x['root'] == i for x in items),
               'bytes': sum(x['bytes'] for x in items if x['root'] == i)} for i, root in enumerate(roots)]
    public = {'status': 'ready', 'fingerprint': private['fingerprint'], 'created': now,
              'expires': now + 600, 'file_count': len(items), 'estimated_bytes': sum(x['bytes'] for x in items),
              'minimum_age_days': 7, 'groups': groups, 'execution_effect': 'none'}
    return private, public

def execute_plan(plan, fingerprint, now, roots=ROOTS, unlink=None):
    if plan.get('state') != 'ready' or now > plan['expires'] or not hmac.compare_digest(plan['fingerprint'], fingerprint):
        raise ValueError('plan expired, changed or already used')
    paths = []
    for item in plan['items']:
        if type(item['root']) is not int or not 0 <= item['root'] < len(roots):
            raise ValueError('invalid root')
        p = safe_file(roots[item['root']], item['relative'])
        s = regular(p)
        if identity(s) != item['identity'] or now - s.st_mtime < MIN_AGE or now - s.st_ctime < MIN_AGE:
            raise ValueError('cache changed; scan again')
        paths.append((p, item))
    removed = freed = 0
    before = os.statvfs('/').f_bavail * os.statvfs('/').f_frsize
    try:
        for p, item in paths:
            if identity(regular(p)) != item['identity']:
                raise ValueError('cache changed during cleanup')
            (unlink or Path.unlink)(p)
            removed += 1
            freed += item['bytes']
    except (OSError, ValueError):
        return {'status': 'failed', 'message': 'Cleanup stopped; scan again. No automatic retry.',
                'removed_files': removed, 'removed_allocated_bytes': freed, 'execution_effect': 'package_cache_cleanup_attempted'}
    after = os.statvfs('/').f_bavail * os.statvfs('/').f_frsize
    return {'status': 'succeeded', 'removed_files': removed, 'removed_allocated_bytes': freed,
            'disk_available_before': before, 'disk_available_after': after,
            'execution_effect': 'package_cache_cleanup' if removed else 'none'}

def process(base=BASE):
    import fcntl
    config = json.loads((base / 'config.json').read_text())
    with (base / 'worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in sorted((base / 'requests').glob('*.json'))[:8]:
            rid = path.stem
            if len(rid) != 32 or any(c not in '0123456789abcdef' for c in rid):
                continue
            receipt = base / 'receipts' / (rid + '.json')
            try:
                s = regular(path)
                if s.st_uid != config['request_uid'] or s.st_size > 2048 or s.st_mode & 0o077:
                    raise ValueError('invalid request owner or size')
                req = json.loads(path.read_text())
                if receipt.exists():
                    continue
                now = int(time.time())
                if req.get('id') != rid or req.get('operator') != config['owner_email'] or not 0 <= now - req['created'] <= 300:
                    raise ValueError('request expired or unauthorized')
                if req.get('action') == 'scan' and set(req) == {'id', 'operator', 'created', 'action'}:
                    private, public = make_plan(now)
                    atomic(base / 'plans' / (rid + '.json'), private)
                    result = {**public, 'plan_id': rid}
                elif req.get('action') == 'execute' and set(req) == {'id', 'operator', 'created', 'action', 'plan_id', 'fingerprint'}:
                    pid = req['plan_id']
                    if not isinstance(pid, str) or len(pid) != 32 or any(c not in '0123456789abcdef' for c in pid):
                        raise ValueError('invalid plan')
                    target = base / 'plans' / (pid + '.json')
                    plan = json.loads(target.read_text())
                    if plan.get('state') != 'ready' or now > plan['expires'] or not hmac.compare_digest(plan['fingerprint'], req['fingerprint']):
                        raise ValueError('plan expired or already consumed')
                    # Consume durably before any unlink. A crash never authorizes a replay.
                    consumed = {**plan, 'state': 'consumed'}
                    atomic(target, consumed)
                    atomic(receipt, {'id': rid, 'status': 'executing', 'at': now, 'execution_effect': 'package_cache_cleanup_started'}, config['reader_gid'])
                    result = execute_plan(plan, req['fingerprint'], now)
                else:
                    raise ValueError('unsupported operation')
                atomic(receipt, {**result, 'id': rid, 'at': int(time.time())}, config['reader_gid'])
            except (OSError, ValueError, KeyError, TypeError):
                atomic(receipt, {'id': rid, 'status': 'rejected', 'message': 'Request invalid, stale or cache changed. Scan again. No automatic retry.', 'execution_effect': 'none'}, config['reader_gid'])
            finally:
                path.unlink(missing_ok=True)

if __name__ == '__main__':
    process()
