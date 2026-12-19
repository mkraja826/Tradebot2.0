"""Existing diagnostics timer companion. No shell, network or writable journal."""
import json
import os
import stat
import tempfile
from pathlib import Path
from .contract import build, validate, encode
from .capture import capture

TARGET = Path("/var/lib/recover-gold-reporting/current.json")
LIMIT = 4_000_000


def publish(snapshot, target=TARGET):
    validate(snapshot)
    data = encode(snapshot)
    if len(data)>LIMIT or target.parent.resolve()!=target.parent:
        raise ValueError("invalid reporting target")
    fd, name = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data)
            os.fchmod(fd,0o640)
            f.flush()
            os.fsync(fd)
        os.replace(name,target)
    finally:
        Path(name).unlink(missing_ok=True)


def read(path=TARGET,now=None):
    if path.resolve()!=path:
        raise ValueError("invalid path")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as stream:
        st=os.fstat(stream.fileno())
        parent=path.parent.stat()
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size>LIMIT
                or st.st_uid!=parent.st_uid or st.st_mode&0o037 or parent.st_mode&0o022):
            raise ValueError("invalid snapshot")
        return validate(json.loads(stream.read(LIMIT+1)),now)


def safe(reader=read):
    try:
        return reader()
    except (OSError,ValueError,KeyError,TypeError,OverflowError,AttributeError,RecursionError):
        return None


if __name__=="__main__":
    publish(build(capture()))
