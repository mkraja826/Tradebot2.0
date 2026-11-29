"""Stage a verified candidate in a new isolated directory; never start services."""
import argparse
import hashlib
import json
import os
import re
import tarfile
from pathlib import Path

PREFIX="recover-release-admin/"
def install(archive,destination,config,expected_sha):
    dest=Path(destination)
    if not re.fullmatch(r"/tmp/recover-install-[A-Za-z0-9_-]+",str(dest)) or dest.resolve()!=dest:
        raise ValueError("isolated staging destination required")
    if set(config)!={"root","operator","policy","health_port","rollback_uid"}:
        raise ValueError("invalid configuration")
    if not re.fullmatch(r"/tmp/[A-Za-z0-9_-]+",config["root"]) or not 1<=config["health_port"]<=65535:
        raise ValueError("invalid isolated target")
    if type(config["rollback_uid"]) is not int or config["rollback_uid"]<=0:
        raise ValueError("invalid signer identity")
    if not re.fullmatch(r"[0-9a-f]{64}",expected_sha): raise ValueError("trusted archive digest required")
    import io
    raw=Path(archive).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_sha: raise ValueError("archive digest mismatch")
    with tarfile.open(fileobj=io.BytesIO(raw),mode="r:gz") as tar:
        members=tar.getmembers()
        names=[m.name for m in members]
        if len(names)!=len(set(names)): raise ValueError("duplicate package path")
        for m in members:
            if not m.isfile() or not re.fullmatch(r"recover-release-admin/(?:systemd/[A-Za-z0-9_.-]+(?:@)?\.(?:service|socket)|[A-Za-z0-9_.-]+)",m.name) or any(p in (".","..") for p in m.name.split("/")):
                raise ValueError("unsafe package member")
        manifest=json.load(tar.extractfile(PREFIX+"PACKAGE-SHA256.json"))
        if set(names)!={PREFIX+n for n in manifest}|{PREFIX+"PACKAGE-SHA256.json"}:
            raise ValueError("package inventory mismatch")
        payload={n:tar.extractfile(PREFIX+n).read() for n in manifest}
        if any(hashlib.sha256(data).hexdigest()!=manifest[n] for n,data in payload.items()):
            raise ValueError("package integrity failure")
    dest.mkdir(mode=0o700)
    for name,data in payload.items():
        target=dest/name
        target.parent.mkdir(mode=0o700,exist_ok=True)
        with target.open("xb") as f: f.write(data)
        target.chmod(0o600)
    with (dest/"isolated-config.json").open("x") as f: json.dump(config,f)
    (dest/"isolated-config.json").chmod(0o600)
    return dest

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("archive")
    p.add_argument("destination")
    p.add_argument("config")
    p.add_argument("sha256")
    a=p.parse_args()
    install(a.archive,a.destination,json.loads(Path(a.config).read_text()),a.sha256)
