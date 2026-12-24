"""Build an offline candidate archive; never install or start services."""
import hashlib
import json
import tarfile
import argparse
import io
import re
import subprocess
from pathlib import Path
from build_vm_connector import git_read

# Review payloads are retained in Git, never imported into the Admin bootstrap.
REVIEW_ONLY={'gold_mark_runtime_payload.py','gold_mark_runtime_payload_test.py','gold_checkpoint_fixture.py','gold_amendment_fixture.py'}
GOLD_BINDING='GOLD-REVIEW-BINDING.json'

def build(output,*,repo=None,revision=None):
    if (repo is None)!=(revision is None):raise ValueError('repository and exact revision required together')
    if repo is not None:
        if not isinstance(revision,str) or not re.fullmatch('[0-9a-f]{40}',revision):raise ValueError('exact commit required')
        actual=git_read(repo,'rev-parse','--verify',revision+'^{commit}',text=True).strip()
        if actual!=revision:raise ValueError('commit object mismatch')
        listing=git_read(repo,'ls-tree','-r','-z',revision,'--','admin_mcp').split(b'\0')
        selected=[]
        fixed={'approval-requirements.lock','recover-release-isolated.service','ISOLATED_APPLICATION_CONTRACT.md',
               'approval.html','approval_page.js','operations.example.json','host-operations.example.json',GOLD_BINDING,"EMA-REVIEW-BINDING.json"}
        for entry in listing:
            if not entry:continue
            header,raw_name=entry.split(b'\t',1);mode,kind,_=header.decode().split();name=raw_name.decode()
            relative=Path(name).relative_to('admin_mcp');parts=relative.parts
            if relative.name in REVIEW_ONLY:continue
            if (len(parts)==1 and (relative.suffix=='.py' and not relative.name.startswith('test_') or relative.name in fixed)
                    or len(parts)==2 and parts[0]=='systemd' and relative.suffix in ('.service','.socket')):
                if kind!='blob' or mode not in ('100644','100755'):raise ValueError('committed regular bootstrap files required')
                selected.append((name,relative.as_posix()))
        if not {'vm_control.py','vm_connector.py','approval_page.js','approval-requirements.lock'}.issubset({name for _,name in selected}):
            raise ValueError('complete committed Admin bootstrap required')
        files={relative:git_read(repo,'show',revision+':'+name) for name,relative in selected}
        files['BUILD-REVISION.json']=json.dumps(dict(commit=revision,source='committed_git_objects'),sort_keys=True).encode()
        return archive(output,files)
    root=Path(__file__).resolve().parent
    files=sorted(p for p in root.glob("*.py") if not p.name.startswith("test_") and p.name not in REVIEW_ONLY)
    files += [root/"approval-requirements.lock",root/"recover-release-isolated.service",root/"ISOLATED_APPLICATION_CONTRACT.md",root/"approval.html",root/"approval_page.js"]
    files += sorted((root/"systemd").glob("*.service"))
    files += sorted((root/"systemd").glob("*.socket"))
    files += [p for p in (root/'operations.example.json',root/'host-operations.example.json') if p.is_file()]
    if (root/GOLD_BINDING).is_file():files.append(root/GOLD_BINDING)
    if (root/"EMA-REVIEW-BINDING.json").is_file():files.append(root/"EMA-REVIEW-BINDING.json")
    source={}
    for p in files:
        if p.is_symlink() or not p.is_file():raise ValueError('unsafe package input')
        source[p.relative_to(root).as_posix()]=p.read_bytes()
    return archive(output,source)


def archive(output,files):
    """Stable compressed bytes for the same committed input, regardless of output name/time."""
    import gzip
    manifest={}
    with open(output,"xb") as raw, gzip.GzipFile(filename="",mode="wb",fileobj=raw,mtime=0) as compressed:
        with tarfile.open(fileobj=compressed,mode="w",format=tarfile.PAX_FORMAT) as archive:
            for name,data in sorted(files.items()):
                manifest[name]=hashlib.sha256(data).hexdigest()
                info=tarfile.TarInfo('recover-release-admin/'+name)
                info.mode=0o644;info.size=len(data);info.mtime=0
                archive.addfile(info,io.BytesIO(data))
            data=json.dumps(manifest,sort_keys=True).encode()
            info=tarfile.TarInfo("recover-release-admin/PACKAGE-SHA256.json")
            info.size=len(data);info.mode=0o644;info.mtime=0
            archive.addfile(info,io.BytesIO(data))
    return manifest

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output")
    parser.add_argument('--repo',type=Path)
    parser.add_argument('--revision')
    args=parser.parse_args()
    build(args.output,repo=args.repo,revision=args.revision)
