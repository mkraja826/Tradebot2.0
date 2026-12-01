"""Prepare a reviewable signed-Admin source addition; never alter the VM."""
import hashlib
import json
from pathlib import Path
import subprocess

ADMIN_BASE="a4e6a5b641a088b97889c4832dac6438781d399d"


def prepare(source,output):
    source,output=Path(source),Path(output)
    head=subprocess.check_output(["git","-C",str(source),"rev-parse","HEAD"],text=True).strip()
    if head!=ADMIN_BASE:raise ValueError("review_exact_admin_base_first")
    relative="admin_mcp/tb2_admin.py"
    committed=subprocess.check_output(["git","-C",str(source),"show",head+":"+relative])
    if (source/relative).read_bytes().replace(b"\r\n",b"\n")!=committed.replace(b"\r\n",b"\n"):
        raise ValueError("admin_worktree_modified")
    text=committed.decode()
    anchor="def register(server, release_manager=None, operation_manager=None):\n"
    if text.count(anchor)!=1:raise ValueError("unexpected_registration_function")
    text=text.replace(anchor,anchor+"    from btc_v3_monitor import register as register_btc_v3\n"
                      "    register_btc_v3(server)\n")
    module=Path(__file__).resolve().parents[1]/"admin_monitor.py"
    output.mkdir(parents=True,exist_ok=False)
    files={"tb2_admin.py":text.encode(),"btc_v3_monitor.py":module.read_bytes()}
    manifest={}
    for name,data in files.items():
        (output/name).write_bytes(data);manifest[name]=hashlib.sha256(data).hexdigest()
    manifest["admin_base"]=head
    (output/"BTC-V3-MONITOR-MANIFEST.json").write_text(json.dumps(manifest,sort_keys=True))
    return manifest


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path);parser.add_argument("output",type=Path)
    args=parser.parse_args();print(json.dumps(prepare(args.source,args.output),sort_keys=True))
