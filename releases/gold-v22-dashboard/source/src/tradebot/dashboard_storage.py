"""Unprivileged, fixed-action maintenance queue; no subprocess or deletion."""
import json
import os
from pathlib import Path
import re
import secrets
import time
import uuid

class StorageMaintenance:
    def __init__(self, directory, owner_email):
        self.directory = Path(directory)
        self.owner_email = owner_email
        if not owner_email or self.directory.resolve() != self.directory:
            raise ValueError('maintenance owner and real directory required')
        self.csrf = secrets.token_hex(32)

    def authorize(self, headers):
        return (headers.get('Origin') == 'https://tradingbot.micirql.com'
                and headers.get('Cf-Access-Authenticated-User-Email', '').lower() == self.owner_email.lower()
                and secrets.compare_digest(headers.get('X-Nexus-Storage-CSRF', ''), self.csrf))

    def submit(self, action, payload, headers):
        if not self.authorize(headers):
            raise PermissionError('authorized same-origin maintenance request required')
        if action not in ('scan', 'execute') or set(payload) != (set() if action == 'scan' else {'plan_id', 'fingerprint'}):
            raise ValueError('unsupported maintenance payload')
        if action == 'execute' and (not re.fullmatch('[a-f0-9]{32}', str(payload['plan_id'])) or not re.fullmatch('[a-f0-9]{64}', str(payload['fingerprint']))):
            raise ValueError('invalid plan reference')
        queue = self.directory / 'requests'
        if len(list(queue.iterdir())) >= 4:
            raise ValueError('maintenance already pending')
        rid = uuid.uuid4().hex
        request = {'id': rid, 'operator': self.owner_email, 'created': int(time.time()), 'action': action, **payload}
        tmp = queue / ('.' + rid)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(request, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, queue / (rid + '.json'))
        return {'id': rid, 'status': 'pending', 'execution_effect': 'none'}

    def status(self, rid):
        if not re.fullmatch('[a-f0-9]{32}', rid):
            raise ValueError('invalid receipt')
        p = self.directory / 'receipts' / (rid + '.json')
        if not p.exists():
            return {'id': rid, 'status': 'pending', 'execution_effect': 'none'}
        if p.is_symlink() or p.stat().st_size > 16000:
            raise ValueError('invalid receipt')
        return json.loads(p.read_text())
