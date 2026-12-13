"""Deterministic unsigned review archive; not an installer or signer."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile


def build(root, output):
    root=Path(root).resolve();output=Path(output)
    commit=subprocess.check_output(['git','-C',str(root),'rev-parse','HEAD'],text=True).strip()
    archived=subprocess.check_output(['git','-C',str(root),'-c','core.autocrlf=false','-c','core.eol=lf','archive','--format=tar',commit,
        'releases/gold-v22/source','releases/gold-v22-dashboard/source/src','research/gold_v22',
        'admin_mcp/enrollment_ingress.py','admin_mcp/enrollment_key_cache.py'])
    with tarfile.open(fileobj=io.BytesIO(archived)) as source:
        code={m.name:source.extractfile(m).read() for m in source if m.isfile()}
    payload={}
    def add(directory,prefix,python_only=False):
        if python_only:
            for name,raw in code.items():
                if name.startswith(directory+'/') and name.endswith('.py'):
                    payload[prefix+'/'+name[len(directory)+1:]]=raw
            return
        for p in sorted((root/directory).rglob('*')):
            if p.is_symlink():raise ValueError('symlink in release input')
            if not p.is_file() or '__pycache__' in p.parts:continue
            if python_only and p.suffix!='.py':continue
            raw=p.read_bytes()
            # Vite retains the input HTML's checkout line endings. Canonicalize
            # that text wrapper; compiled JS/CSS bytes remain untouched.
            if p.suffix=='.html':raw=raw.replace(b'\r\n',b'\n')
            payload[prefix+'/'+p.relative_to(root/directory).as_posix()]=raw
    add('releases/gold-v22/source','gold',True)
    modules=['strategy_registry.py','strategy_analytics.py','shadow_pipeline.py','signal_hypotheses.py','offline_replay.py','policy_preview.py','dashboard/__init__.py','dashboard/backend.py']
    for destination in ['gold/research/gold_v22','dashboard/backend/src/research/gold_v22']:
        for name in modules:payload[destination+'/'+name]=code['research/gold_v22/'+name]
    add('releases/gold-v22-dashboard/source/src','dashboard/backend/src',True)
    add('dashboard-next/dist','dashboard/frontend')
    if 'dashboard/frontend/index.html' not in payload:raise ValueError('compile dashboard before packaging')
    for name in ['enrollment_ingress.py','enrollment_key_cache.py']:
        payload['dashboard/backend/src/admin_mcp/'+name]=code['admin_mcp/'+name]
    manifest=dict(version=1,scope='gold_v22_demo_review_only',source_commit=commit,
        symbol='XAUTUSD',environment='demo',new_strategies='explicit_owner_promotion',
        trading_authorized=False,signature_verified=False,
        baseline_gold='f6950d60adebae02bc16f08b37afb90bc3046d1c',
        baseline_gold_manifest_sha256='2784f150a753160c42b7aff838828154101d59993db055e9e1cef1a02e1ce9bb',
        existing_admin='220f455abd864d2b39ef9bad0e804865b2f255e6',reporting_epoch_ist='2026-12-01',
        files={name:hashlib.sha256(raw).hexdigest() for name,raw in sorted(payload.items())})
    raw=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()
    payload['review-manifest.json']=raw
    output.mkdir(parents=True,exist_ok=True)
    # Keep the identity independent of platform zlib implementations. GitHub
    # compresses the uploaded artifact; no second compression layer is needed.
    archive=output/'gold-v22-review.tar'
    with tarfile.open(archive,mode='w',format=tarfile.USTAR_FORMAT) as tar:
        for name,data in sorted(payload.items()):
            info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data)
            tar.addfile(info,io.BytesIO(data))
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    (output/'review-manifest.json').write_bytes(raw)
    (output/'gold-v22-review.sha256').write_text(digest+'  gold-v22-review.tar\n')
    return dict(source_commit=commit,archive_sha256=digest,manifest_sha256=hashlib.sha256(raw).hexdigest(),files=len(manifest['files']))


OPERATIONAL_SOURCES={
    'f06fcbc5920dce1a34ddff94bbccb153be89ec6b':('346d6de83c9d884ffa51a574618672934c2b3c29','volatility-advisory-runtime-manifest.review.json'),
    '9e200ea60122aea8000f8d0bc6677ffaaddda4ea':('bf57c55160963e241e5301d79c1495fe0c545af5','six-strategy-runtime-manifest.review.json'),
    'ded6a33ed8b62b93844738b9754e304b5309fed8':('e5c0e2169185db092d15a805fe3bef34a0d17051','runtime-manifest.json'),
    'ed569713e8bf5051ee73f082f7fade094bb7cd12':('c97e508dac56b134940cabb63c07ef82e53550a4','runtime-manifest.json'),
    '90b612e2d90b2b1dafd39d08e0032704ecaddc8d':('e5c0e2169185db092d15a805fe3bef34a0d17051','adaptive-sl-runtime-manifest.review.json'),
}
ADAPTIVE_SL_COMMIT='90b612e2d90b2b1dafd39d08e0032704ecaddc8d'


SIX_STRATEGY_COMMIT='9e200ea60122aea8000f8d0bc6677ffaaddda4ea'
VOLATILITY_ADVISORY_COMMIT='f06fcbc5920dce1a34ddff94bbccb153be89ec6b'


def build_operational(root,output,*,commit=VOLATILITY_ADVISORY_COMMIT):
    """Materialize the frozen engine candidate, not the moving Admin commit."""
    root=Path(root).resolve();output=Path(output)
    if commit not in OPERATIONAL_SOURCES:raise ValueError('exact reviewed operational source required')
    prefix='releases/gold-v22/source/'
    raw=subprocess.check_output(['git','-C',str(root),'-c','core.autocrlf=false','archive',commit,
        prefix.rstrip('/'),'research/gold_v22'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as source:
        files={m.name:source.extractfile(m).read() for m in source if m.isfile()}
    payload={name[len(prefix):]:data for name,data in files.items() if name.startswith(prefix)}
    for name in ('strategy_registry.py','signal_hypotheses.py','shadow_pipeline.py'):
        path='research/gold_v22/'+name;payload[path]=files[path]
    manifest_commit,manifest_name=OPERATIONAL_SOURCES[commit]
    manifest_raw=subprocess.check_output(['git','-C',str(root),'show',manifest_commit+':releases/gold-v22/'+manifest_name])
    manifest=json.loads(manifest_raw)
    if (manifest['candidate_source_commit']!=commit or manifest['sha256']!={n:hashlib.sha256(v).hexdigest() for n,v in sorted(payload.items())}):
        raise ValueError('frozen V2.2 inventory mismatch')
    canonical=json.dumps(manifest,sort_keys=True,separators=(',',':')).encode()
    if commit in (ADAPTIVE_SL_COMMIT,SIX_STRATEGY_COMMIT,VOLATILITY_ADVISORY_COMMIT) and manifest_raw!=canonical:
        raise ValueError('canonical frozen V2.2 manifest required')
    manifest_raw=canonical
    payload['gold-v22-runtime-manifest.json']=manifest_raw
    output.mkdir(parents=True,exist_ok=True)
    archive=output/'gold-v22-runtime.tar'
    with tarfile.open(archive,'w',format=tarfile.USTAR_FORMAT) as tar:
        for name,data in sorted(payload.items()):
            info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data)
            tar.addfile(info,io.BytesIO(data))
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    (output/'gold-v22-runtime.sha256').write_text(digest+'  gold-v22-runtime.tar\n')
    return dict(gold_commit=commit,files=len(payload)-1,manifest_sha256=hashlib.sha256(manifest_raw).hexdigest(),
        archive_sha256=digest,deployment_authorized=False)


if __name__=='__main__':
    print(json.dumps(build(Path(__file__).resolve().parents[2],Path('review-artifacts/gold-v22')),sort_keys=True))
    print(json.dumps(build_operational(Path(__file__).resolve().parents[2],Path('review-artifacts/gold-v22')),sort_keys=True))
