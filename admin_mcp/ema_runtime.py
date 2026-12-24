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

def observe():
    before = service_state()

    if before['ActiveState'] != 'active':
        raise RuntimeError('EMA service inactive')

    pid = int(before['MainPID'])
    if pid <= 0:
        raise RuntimeError('Invalid runtime PID')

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

    data = json.loads(HEARTBEAT.read_text())
    age = time.time() - data['timestamp']

    if (
        data['pid'] != pid
        or data['symbol'] != 'XAUTUSD'
        or data['mode'] != 'demo_ema_multiframe'
        or not 0 <= age <= 60
    ):
        raise RuntimeError('Invalid EMA heartbeat')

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
        'signature_verified': False,
        'deployment_authorized': False,
        'execution_effect': 'none',
    }
