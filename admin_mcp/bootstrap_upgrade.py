"""Root-only signed bootstrap exchange; never changes units or restarts services.

Invoke only from an independently authenticated owner maintenance session.
Release signatures authenticate code, not permission to execute this utility.
Production paths are fixed in main; the library accepts isolated CI fixtures.
"""
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import tarfile
import time
if __name__=='__main__':
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from bootstrap_rollback import DOMAIN as ROLLBACK_DOMAIN

from approval_activation_guard import activation_lock, sync_directory
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN = b'recover-admin-bootstrap-v1\0'
PREFIX = 'recover-release-admin/'
MAX_BYTES = 32 * 1024 * 1024


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def sha(data):return hashlib.sha256(data).hexdigest()


def regular(path, limit=MAX_BYTES):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o022 or
                info.st_nlink!=1 or info.st_size>limit):
            raise PermissionError('protected bounded regular input required')
        if any(name.startswith('system.posix_acl_') for name in os.listxattr(stream.fileno())):
            raise PermissionError('extended ACL requires separate review')
        data=stream.read(limit+1)
        if len(data)>limit:raise ValueError('oversized input')
        return data


def protected_tree(path):
    """Refuse symlinks, writable ancestors, ACLs and unexpected submounts."""
    for entry in (*reversed(path.parents),path):
        info=entry.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=0 or info.st_mode & 0o022:
            raise PermissionError('protected root directory required')
        if any(name.startswith('system.posix_acl_') for name in os.listxattr(entry,follow_symlinks=False)):
            raise PermissionError('extended ACL requires separate review')


def name(value):
    if (not isinstance(value,str) or not re.fullmatch(
            r'(?:systemd/[A-Za-z0-9_.@-]+\.(?:service|socket)|[A-Za-z0-9_.-]+)',value)
            or value in ('.','..')):
        raise ValueError('invalid bootstrap member')
    return value


def inventory(path, expected=None):
    protected_tree(path)
    raw=regular(path/'PACKAGE-SHA256.json',1024*1024)
    if expected is not None and sha(raw)!=expected:raise PermissionError('bootstrap manifest mismatch')
    manifest=json.loads(raw)
    if type(manifest) is not dict or not manifest:raise ValueError('bootstrap inventory required')
    files=set()
    device=path.stat().st_dev
    for item in path.rglob('*'):
        info=item.lstat()
        if info.st_dev!=device:raise PermissionError('unexpected bootstrap mount')
        if stat.S_ISDIR(info.st_mode):
            protected_tree(item)
            if item.relative_to(path).as_posix()!='systemd':raise ValueError('unexpected bootstrap directory')
        else:
            relative=item.relative_to(path).as_posix();name(relative)
            data=regular(item)
            files.add(relative)
            if relative!='PACKAGE-SHA256.json' and (relative not in manifest or sha(data)!=manifest[relative]):
                raise PermissionError('bootstrap file mismatch')
    if files!=set(manifest)|{'PACKAGE-SHA256.json'}:raise ValueError('bootstrap inventory mismatch')
    revision=json.loads(regular(path/'BUILD-REVISION.json',1024))
    if (set(revision)!={'commit','source'} or revision['source']!='committed_git_objects' or
            not re.fullmatch('[0-9a-f]{40}',revision['commit'])):
        raise ValueError('committed bootstrap required')
    return revision['commit'],sha(raw)


def sync_tree(path, expected):
    inventory(path,expected)
    for item in path.rglob('*'):
        if item.is_file():
            fd=os.open(item,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:os.fsync(fd)
            finally:os.close(fd)
    if (path/'systemd').exists():sync_directory(path/'systemd')
    sync_directory(path)


def unpack(raw, manifest, signature, key):
    if len(raw)>MAX_BYTES or len(manifest)>16384:raise ValueError('oversized package')
    Ed25519PublicKey.from_public_bytes(key).verify(signature,DOMAIN+manifest)
    spec=json.loads(manifest)
    if (canonical(spec)!=manifest or set(spec)!=
            {'version','commit','sequence','archive_sha256','package_sha256','target'} or
            spec['version']!=1 or type(spec['sequence']) is not int or spec['sequence']<1 or
            not re.fullmatch('[0-9a-f]{40}',spec['commit']) or
            any(not re.fullmatch('[0-9a-f]{64}',spec[k]) for k in ('archive_sha256','package_sha256')) or
            spec['archive_sha256']!=sha(raw)):
        raise ValueError('invalid signed bootstrap release')
    files={};size=0
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
        for member in archive:
            if not member.isfile() or not member.name.startswith(PREFIX):raise ValueError('regular package members required')
            relative=name(member.name[len(PREFIX):])
            size+=member.size
            if relative in files or len(files)>=512 or member.size<0 or size>MAX_BYTES:
                raise ValueError('bounded unique package required')
            files[relative]=archive.extractfile(member).read()
    package=files.get('PACKAGE-SHA256.json',b'')
    if sha(package)!=spec['package_sha256']:raise PermissionError('signed inventory mismatch')
    hashes=json.loads(package)
    if type(hashes) is not dict or set(files)!=set(hashes)|{'PACKAGE-SHA256.json'}:
        raise ValueError('package inventory mismatch')
    if any(sha(files[n])!=value for n,value in hashes.items()):raise PermissionError('package content mismatch')
    if json.loads(files['BUILD-REVISION.json'])!={'commit':spec['commit'],'source':'committed_git_objects'}:
        raise PermissionError('package revision mismatch')
    return spec,files


def publish(path, data):
    temporary=path.with_name(path.name+'.new')
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
    os.replace(temporary,path);sync_directory(path.parent)


def exchange(left,right):
    libc=ctypes.CDLL(None,use_errno=True)
    call=libc.renameat2
    call.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    call.restype=ctypes.c_int
    if call(-100,os.fsencode(left),-100,os.fsencode(right),2)!=0:
        error=ctypes.get_errno();raise OSError(error,os.strerror(error))


def reconcile(base):
    """Read only: report observed content after an interrupted exchange/fsync.

    Never retry or infer a successful durable commit from a process crash.
    """
    protected_tree(base)
    current=inventory(base/'bootstrap')
    journal=base/'.bootstrap-upgrade.json'
    state=json.loads(regular(journal,65536)) if journal.exists() else None
    return dict(current_commit=current[0],current_manifest_sha256=current[1],journal=state,
                reconciliation_required=bool(state and state['status'] not in ('completed','rolled_back','aborted')))


def resolve(base, key, observed_target, expected_journal_sha256, expected_active_commit):
    """Explicit new owner maintenance action, never an automatic retry.

    Reverify both complete trees and signed evidence, then establish durability
    now. Preserve that the interrupted action's original outcome was unknown.
    """
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    protected_tree(base)
    with activation_lock(base):
        journal=base/'.bootstrap-upgrade.json'
        raw=regular(journal,65536)
        if sha(raw)!=expected_journal_sha256:raise PermissionError('reconciliation journal changed')
        record=json.loads(raw)
        if record['status'] not in ('prepared','rollback_prepared'):raise PermissionError('no interrupted exchange')
        if (type(record['sequence']) is not int or record['sequence']<1 or
                record['backup']!='.bootstrap-'+str(record['sequence'])):
            raise ValueError('invalid reconciliation scope')
        evidence=base/('.bootstrap-evidence-'+str(record['sequence']));protected_tree(evidence)
        manifest=regular(evidence/'manifest.json',16384)
        Ed25519PublicKey.from_public_bytes(key).verify(regular(evidence/'manifest.sig',64),DOMAIN+manifest)
        spec=json.loads(manifest)
        if (sha(manifest)!=record['signed_manifest_sha256'] or
                (spec['sequence'],spec['commit'],spec['package_sha256'],spec['target'])!=
                (record['sequence'],record['target'],record['target_manifest'],observed_target) or
                observed_target!=record['target_identity']):
            raise PermissionError('reconciliation signed scope mismatch')
        current=inventory(base/'bootstrap');backup=inventory(base/record['backup'])
        source=(record['source'],record['source_manifest'])
        target=(record['target'],record['target_manifest'])
        if current[0]!=expected_active_commit or (current,backup) not in ((source,target),(target,source)):
            raise PermissionError('reconciliation trees changed')
        # No exchange, service restart or replay. Commit only the verified
        # presently observed state, after retrying the durability barrier.
        sync_tree(base/'bootstrap',current[1]);sync_tree(base/record['backup'],backup[1]);sync_directory(base)
        old_status=record['status']
        record.update(status=('completed' if current==target else
                              'rolled_back' if old_status=='rollback_prepared' else 'aborted'),
                      prior_status=old_status,prior_outcome='unknown',
                      reconciled_at=int(time.time()),reconciled_active_commit=current[0])
        publish(journal,canonical(record))
        return record


def activate(base, raw, manifest, signature, key, target, source, source_manifest):
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    protected_tree(base)
    spec,files=unpack(raw,manifest,signature,key)
    if spec['target']!=target:raise PermissionError('wrong independently verified VM')
    with activation_lock(base):
        state=reconcile(base)
        if state['reconciliation_required']:raise PermissionError('prior upgrade requires reconciliation')
        if (state['current_commit'],state['current_manifest_sha256'])!=(source,source_manifest):
            raise PermissionError('source changed; new owner authorization required')
        previous=state['journal']
        if previous and spec['sequence']<=previous['sequence']:raise PermissionError('bootstrap sequence replay')
        # Establish durability of the verified rollback baseline as well.
        sync_tree(base/'bootstrap',source_manifest)
        stage=base/('.bootstrap-'+str(spec['sequence']))
        stage.mkdir(mode=0o700)
        for relative,data in files.items():
            path=stage/relative
            path.parent.mkdir(mode=0o755,exist_ok=True)
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o644)
            with os.fdopen(fd,'wb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        # The connector/approval UIDs must be able to traverse installed code.
        # This tree contains signed public code, never credentials or journals.
        stage.chmod(0o755)
        if (stage/'systemd').exists():sync_directory(stage/'systemd')
        sync_directory(stage);sync_directory(base)
        inventory(stage,spec['package_sha256'])
        record=dict(status='prepared',sequence=spec['sequence'],source=source,source_manifest=source_manifest,
                    target=spec['commit'],target_manifest=spec['package_sha256'],backup=stage.name,
                    signed_manifest_sha256=sha(manifest),target_identity=target)
        # Persist the exact signed evidence and ambiguous state before exchange.
        evidence=base/('.bootstrap-evidence-'+str(spec['sequence']))
        evidence.mkdir(mode=0o700)
        publish(evidence/'manifest.json',manifest);publish(evidence/'manifest.sig',signature)
        publish(base/'.bootstrap-upgrade.json',canonical(record))
        exchange(base/'bootstrap',stage)
        sync_directory(base)
        inventory(base/'bootstrap',spec['package_sha256']);inventory(stage,source_manifest)
        record['status']='completed'
        publish(base/'.bootstrap-upgrade.json',canonical(record))
        return record


def rollback(base, authorization, signature, rollback_key, release_key, observed_target, now=None):
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    protected_tree(base)
    if rollback_key==release_key:raise PermissionError('independent rollback key required')
    Ed25519PublicKey.from_public_bytes(rollback_key).verify(signature,ROLLBACK_DOMAIN+authorization)
    auth=json.loads(authorization);now=int(time.time()) if now is None else now
    if (canonical(auth)!=authorization or set(auth)!={'root','from','to','nonce','created','expires','target',
                                                    'from_manifest_sha256','to_manifest_sha256'} or
            auth['root']!=str(base) or not re.fullmatch('[0-9a-f]{64}',auth['nonce']) or
            type(auth['created']) is not int or type(auth['expires']) is not int or
            not auth['created']<=now<auth['expires']<=auth['created']+300):
        raise PermissionError('invalid rollback scope or lifetime')
    with activation_lock(base):
        state=reconcile(base);record=state['journal']
        if state['reconciliation_required'] or not record or record['status']!='completed':
            raise PermissionError('unreconciled upgrade')
        if auth['target']!=observed_target or observed_target!=record['target_identity']:
            raise PermissionError('wrong independently verified rollback VM')
        if (auth['from'],auth['to'])!=(record['target'],record['source']):raise PermissionError('wrong rollback revisions')
        if (auth['from_manifest_sha256'],auth['to_manifest_sha256'])!=(record['target_manifest'],record['source_manifest']):
            raise PermissionError('wrong rollback manifests')
        inventory(base/'bootstrap',record['target_manifest'])
        if record['backup']!='.bootstrap-'+str(record['sequence']):raise ValueError('invalid backup location')
        backup=base/record['backup'];inventory(backup,record['source_manifest'])
        nonce=base/('.bootstrap-used-'+auth['nonce'])
        fd=os.open(nonce,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:os.fsync(fd)
        finally:os.close(fd)
        sync_directory(base)
        record['status']='rollback_prepared';publish(base/'.bootstrap-upgrade.json',canonical(record))
        exchange(base/'bootstrap',backup);sync_directory(base)
        inventory(base/'bootstrap',record['source_manifest'])
        record['status']='rolled_back';publish(base/'.bootstrap-upgrade.json',canonical(record))
        return record


def request_rollback(base, operator, observed_target, *, mode='offline'):
    """Obtain public signed evidence from the distinct protected signer UID.

    Failure is never retried here: the signer may already have consumed a
    request. Its durable ledger must be inspected before a new owner request.
    """
    import subprocess
    import sys
    from vm_release import trusted
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    state=reconcile(base);record=state['journal']
    if state['reconciliation_required'] or not record or record['status']!='completed':
        raise PermissionError('completed bootstrap upgrade required')
    if record['target_identity']!=observed_target:raise PermissionError('wrong rollback VM')
    scope=dict(root=str(base),from_commit=record['target'],commit_sha=record['source'],
               from_manifest_sha256=record['target_manifest'],to_manifest_sha256=record['source_manifest'],
               target=observed_target)
    if mode not in ('offline','socket'):raise ValueError('explicit protected signer mode required')
    if Path(__file__).resolve().parent!=base/'bootstrap':raise PermissionError('installed signed rollback client required')
    inventory(base/'bootstrap',record['target_manifest'])
    account='recover-rollback' if mode=='offline' else 'recover-approval'
    filename='bootstrap_rollback.py' if mode=='offline' else 'bootstrap_rollback_client.py'
    client=trusted(base/'bootstrap'/filename)
    result=subprocess.run(['/usr/sbin/runuser','-u',account,'--',sys.executable,
                           '-I','-B',str(client),'--operator',operator],input=canonical(scope),
                          capture_output=True,timeout=15,check=False)
    if result.returncode!=0 or len(result.stdout)>8192:
        raise RuntimeError('independent bootstrap authorization denied or unconfirmed; do not retry')
    response=json.loads(result.stdout)
    if type(response) is not dict or set(response)!={'authorization','signature'}:
        raise ValueError('invalid independent bootstrap response')
    return canonical(response['authorization']),bytes.fromhex(response['signature'])


def main():
    import argparse
    from install_shell_operations import metadata_target
    from vm_release import trusted
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    upgrade=sub.add_parser('activate')
    for field in ('archive','manifest','signature'):
        upgrade.add_argument('--'+field,type=Path,required=True)
    for field in ('approved-revision','source-revision','source-manifest-sha256','release-key-sha256'):
        upgrade.add_argument('--'+field,required=True)
    sub.add_parser('inspect')
    resolution=sub.add_parser('resolve')
    resolution.add_argument('--expected-journal-sha256',required=True)
    resolution.add_argument('--expected-active-commit',required=True)
    undo=sub.add_parser('rollback')
    authority=undo.add_mutually_exclusive_group(required=True)
    authority.add_argument('--authorization',type=Path)
    authority.add_argument('--operator')
    undo.add_argument('--signature',type=Path)
    undo.add_argument('--signer-mode',choices=('offline','socket'),default='offline')
    args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    base=Path('/opt/recover-admin-v2')
    if args.command=='inspect':result=reconcile(base)
    else:
        key=regular(trusted(Path('/etc/recover-admin-v2/release.pub')),32)
        if args.command=='resolve':
            result=resolve(base,key,metadata_target(),args.expected_journal_sha256,args.expected_active_commit)
        elif args.command=='activate':
            if sha(key)!=args.release_key_sha256:raise PermissionError('release key pin mismatch')
            raw=regular(trusted(args.archive))
            manifest=regular(trusted(args.manifest),16384)
            signature=regular(trusted(args.signature),64)
            spec,_=unpack(raw,manifest,signature,key)
            if spec['commit']!=args.approved_revision:raise PermissionError('unapproved target revision')
            result=activate(base,raw,manifest,signature,key,metadata_target(),
                            args.source_revision,args.source_manifest_sha256)
        else:
            rollback_key=regular(trusted(Path('/etc/recover-admin-v2/rollback.pub')),32)
            target=metadata_target()
            if args.operator:
                if args.signature is not None:raise ValueError('do not mix signer and file authorizations')
                authorization,signature=request_rollback(base,args.operator,target,mode=args.signer_mode)
            else:
                if args.signature is None:raise ValueError('detached signature required')
                authorization=regular(trusted(args.authorization),16384)
                signature=regular(trusted(args.signature),64)
            result=rollback(base,authorization,signature,rollback_key,key,target)
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
