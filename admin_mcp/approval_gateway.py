"""Production approval ingress; no request issuance or execution routes."""
import os
from pathlib import Path
import pwd
import sqlite3
import stat
import sys

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from approval_release_startup import read_config
from approval_web import application
from enrollment_key_cache import load_keys

CONFIG = Path('/etc/recover-admin-v2/gateway.json')
DATABASE = Path('/var/lib/recover-approval/passkeys.sqlite')
ROLLBACK_SOCKET = '/run/recover-rollback/signer.sock'


def build(config=CONFIG):
    """Fail closed before opening the listener; preserve the independent signer."""
    approval_uid = pwd.getpwnam('recover-approval').pw_uid
    rollback_uid = pwd.getpwnam('recover-rollback').pw_uid
    if os.geteuid() != approval_uid or approval_uid == 0 or rollback_uid in (0, approval_uid):
        raise PermissionError('distinct unprivileged approval and signer identities required')
    cfg = read_config(config)
    if set(cfg) != {'approval_database', 'policy', 'access'}:
        raise ValueError('invalid production gateway configuration')
    database = Path(cfg['approval_database'])
    if database != DATABASE or database.resolve() != database:
        raise PermissionError('production approval registry required')
    info = database.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != approval_uid or info.st_mode & 0o077 or info.st_nlink != 1:
        raise PermissionError('private approval registry required')
    # Validate the existing root-owned Access cache before accepting traffic.
    load_keys()

    def connect():
        return sqlite3.connect(database.as_uri() + '?mode=rw', uri=True, timeout=5)

    return application(connect, cfg['policy'], cfg['access'], load_keys,
                       rollback_peer=(ROLLBACK_SOCKET, rollback_uid))


def main():
    from waitress import serve
    app = build()
    serve(app, host='127.0.0.1', port=18768, threads=4,
          max_request_body_size=131072, max_request_header_size=32768,
          channel_timeout=15, clear_untrusted_proxy_headers=True)


if __name__ == '__main__':
    main()
