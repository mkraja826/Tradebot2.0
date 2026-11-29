"""Release verification for isolated activation; trust key supplied out of band."""
import sqlite3
import re
from pathlib import Path
from contextlib import closing
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from approval_audit_chain import canonical
from approval_retention_release import verify_release

DOMAIN=b"recover-retention-release-v1\x00"
def verify(directory,commit,manifest,signature,public_key,database):
    if type(manifest) is not dict or set(manifest)!={"commit","schema","files"} or manifest["commit"]!=commit or not re.fullmatch("[0-9a-f]{40}",commit) or type(manifest["schema"]) is not int or manifest["schema"]!=1:
        raise ValueError("invalid release binding")
    Ed25519PublicKey.from_public_bytes(public_key).verify(signature,DOMAIN+canonical(manifest))
    verify_release(directory,manifest["files"])
    with closing(sqlite3.connect(Path(database).resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchone()!=("ok",) or db.execute("PRAGMA user_version").fetchone()!=(manifest["schema"],):
            raise ValueError("incompatible retention database")
        columns=db.execute("PRAGMA table_info(remote_checkpoints)").fetchall()
        if [(x[1],x[2],x[5]) for x in columns]!=[("archive","TEXT",1),("count","INTEGER",0),("head","TEXT",0)]:
            raise ValueError("incompatible retention table")
    return True
