"""Fresh isolated state only; no system account or live service mutation."""
import os
import re
import sqlite3
from pathlib import Path
from contextlib import closing
import approval_intent
import approval_execution
import approval_webauthn
from enrollment_store import initialize_enrollment

def provision(root):
    root=Path(root)
    if not re.fullmatch(r"/tmp/recover-state-[A-Za-z0-9_-]+",str(root)) or root.resolve()!=root:
        raise ValueError("isolated state required")
    root.mkdir(mode=0o700)
    (root/"ISOLATED_TEST_ONLY").touch(mode=0o600)
    for name in ("releases","metadata"):
        (root/name).mkdir(mode=0o700)
    def database(name):
        path=root/name
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        os.close(fd)
        return sqlite3.connect(path)
    with closing(database("approvals.sqlite")) as db:
        approval_intent.initialize(db)
        approval_execution.initialize(db)
        approval_webauthn.initialize(db)
        initialize_enrollment(db)
    with closing(database("retention.sqlite")) as db:
        db.execute("CREATE TABLE remote_checkpoints (archive TEXT PRIMARY KEY,count INTEGER NOT NULL,head TEXT NOT NULL)")
        db.execute("PRAGMA user_version=1")
        db.commit()
    return root
