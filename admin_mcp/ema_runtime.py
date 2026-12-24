"""Read-only standalone EMA runtime observation."""

import json
import re
import subprocess
import time
from pathlib import Path

UNIT = 'recover-gold-clean-ema.service'
ROOT = Path('/opt/recover-gold/clean-releases')
CURRENT = Path('/opt/recover-gold/clean-current')
HEARTBEAT = Path(
    '/var/lib/recover-gold-clean/ema_status.json'
)

def service_state():
    raw = subprocess.check_output([
        'systemctl', 'show', UNIT,
        '-p', 'MainPID',
        '-p', 'ActiveState',
        '-p', 'SubState',
    ], text=True)

    return dict(
        line.split('=', 1)
        for line in raw.splitlines()
        if '=' in line
    )


def verify_ownership(pid):
    import os
    import pwd
    import stat

    owner = pwd.getpwnam('recovertrading').pw_uid
    proc = Path(f'/proc/{pid}')

    if proc.stat().st_uid != owner:
        raise PermissionError('Runtime owner mismatch')

    lock = Path(
        '/var/lib/recover-gold-clean/orders.sqlite.lock'
    )

    info = lock.lstat()

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != owner
        or info.st_mode & 0o077
        or info.st_nlink != 1
    ):
        raise PermissionError('Invalid runtime lock')

    key = (
        os.major(info.st_dev),
        os.minor(info.st_dev),
        info.st_ino
    )

    holders = []

    for line in Path('/proc/locks').read_text().splitlines():
        row = line.split()

        if len(row) < 8:
            continue

        if row[1:4] != ['FLOCK', 'ADVISORY', 'WRITE']:
            continue

        parts = row[5].split(':')

        if len(parts) != 3:
            continue

        observed = (
            int(parts[0], 16),
            int(parts[1], 16),
            int(parts[2])
        )

        if observed == key:
            holders.append(int(row[4]))

    if holders != [pid]:
        raise PermissionError('Exclusive runtime lock unverified')

    return True



def process_start_ticks(pid):
    raw = Path(f'/proc/{pid}/stat').read_text()
    tail = raw[raw.rfind(')') + 1:].split()

    if len(tail) < 20 or not tail[19].isdigit():
        raise RuntimeError('Process identity unavailable')

    return int(tail[19])



def read_heartbeat():
    import os
    import pwd
    import stat

    owner = pwd.getpwnam('recovertrading').pw_uid

    fd = os.open(
        HEARTBEAT,
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    )

    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != owner
            or info.st_mode & 0o077
            or info.st_nlink != 1
        ):
            raise PermissionError('Untrusted heartbeat')

        raw = stream.read(65537)

    if not raw or len(raw) > 65536:
        raise ValueError('Invalid heartbeat size')

    data = json.loads(raw)

    if not isinstance(data, dict):
        raise ValueError('Invalid heartbeat schema')

    return data


def observe():
    before = service_state()

    if before['ActiveState'] != 'active':
        raise RuntimeError('EMA service inactive')

    pid = int(before['MainPID'])
    if pid <= 0:
        raise RuntimeError('Invalid runtime PID')

    verify_ownership(pid)

    started = process_start_ticks(pid)

    release = CURRENT.resolve(strict=True)
    cwd = Path(f'/proc/{pid}/cwd').resolve(strict=True)

    if release != cwd or release.parent != ROOT:
        raise RuntimeError('Runtime release mismatch')

    match = re.fullmatch(
        r'([0-9a-f]{40})-standalone',
        release.name
    )

    if not match:
        raise RuntimeError('Invalid release identity')

    data = read_heartbeat()
    age = time.time() - data['timestamp']

    if (
        data['pid'] != pid
        or data['symbol'] != 'XAUTUSD'
        or data['mode'] != 'demo_ema_multiframe'
        or not 0 <= age <= 60
    ):
        raise RuntimeError('Invalid EMA heartbeat')

    verify_ownership(pid)

    if process_start_ticks(pid) != started:
        raise RuntimeError('Process identity changed')

    if service_state() != before:
        raise RuntimeError('Runtime changed during observation')

    return {
        'status': 'observed',
        'pid': pid,
        'commit_sha': match.group(1),
        'symbol': 'XAUTUSD',
        'environment': 'demo',
        'strategy': 'ema_multiframe',
        'heartbeat_age': round(age, 2),
        'controller_status': data['controller']['status'],
        'error_count': len(data['errors']),
        'runtime_path_matched': True,
        'runtime_lock_verified': True,
        'process_identity_verified': True,
        'heartbeat_file_verified': True,
        'signature_verified': False,
        'deployment_authorized': False,
        'execution_effect': 'none',
    }
