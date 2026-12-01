"""Package isolated source and the locked pure-Python WebSocket wheel offline."""
import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ENTRY="""import runpy
runpy.run_module('btc_v2_research.service',run_name='__main__')
"""

def pack(files):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        for name,content in sorted(files.items()):
            info=zipfile.ZipInfo(name)
            info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,content)
    return out.getvalue()

def build(wheel,output):
    raw=wheel.read_bytes()
    lock=(ROOT/"requirements-stream.txt").read_text().split("--hash=sha256:")[1].strip()
    if hashlib.sha256(raw).hexdigest()!=lock:
        raise ValueError("dependency digest mismatch")
    files={"__main__.py":ENTRY.encode(),"btc_v2_research/__init__.py":b""}
    for source in ROOT.glob("*.py"):
        if not source.name.startswith("test_"):
            files["btc_v2_research/"+source.name]=source.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for name in archive.namelist():
            if name.startswith("websockets/") or ".dist-info/" in name:
                files[name]=archive.read(name)
    package={"collector.pyz":pack(files)}
    for name in ("recover-btc-v2-research.service","logrotate.conf","OPERATIONS.md"):
        package[name]=(ROOT/"deploy"/name).read_bytes()
    package["manifest.json"]=json.dumps({n:hashlib.sha256(v).hexdigest() for n,v in package.items()},
                                         sort_keys=True,indent=2).encode()
    with output.open("xb") as fp:
        fp.write(pack(package))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("wheel",type=Path)
    p.add_argument("output",type=Path)
    args=p.parse_args()
    build(args.wheel,args.output)
