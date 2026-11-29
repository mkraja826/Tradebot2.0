"""Build an offline candidate archive; never install or start services."""
import hashlib
import json
import tarfile
import argparse
from pathlib import Path

def build(output):
    root=Path(__file__).resolve().parent
    files=sorted(p for p in root.glob("*.py") if not p.name.startswith("test_"))
    files += [root/"approval-requirements.lock",root/"recover-release-isolated.service",root/"ISOLATED_APPLICATION_CONTRACT.md",root/"approval.html",root/"approval_page.js"]
    files += sorted((root/"systemd").glob("*.service"))
    files += sorted((root/"systemd").glob("*.socket"))
    manifest={}
    with tarfile.open(output,"x:gz") as archive:
        for p in files:
            if p.is_symlink() or not p.is_file(): raise ValueError("unsafe package input")
            name=str(p.relative_to(root))
            data=p.read_bytes()
            manifest[name]=hashlib.sha256(data).hexdigest()
            archive.add(p,arcname="recover-release-admin/"+name,recursive=False)
        import io
        data=json.dumps(manifest,sort_keys=True).encode()
        info=tarfile.TarInfo("recover-release-admin/PACKAGE-SHA256.json")
        info.size=len(data)
        info.mode=0o644
        archive.addfile(info,io.BytesIO(data))
    return manifest

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output")
    args=parser.parse_args()
    build(args.output)
