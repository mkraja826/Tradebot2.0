"""Initial private signer provisioning from a verified signed bootstrap only.

Owner maintenance entry point, never an MCP handler. Creates no SSH access,
starts no services and does not expand the owner authorization policy. Existing
or partially provisioned trust/state is never overwritten or deleted.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import sqlite3
import stat
import subprocess
if __name__=='__main__':
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from bootstrap_upgrade import regular,protected_tree,unpack,inventory,canonical
from approval_activation_guard import sync_directory


def write_new(path,data,mode,owner=None):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as stream:
        os.fchmod(stream.fileno(),mode)
        if owner is not None:os.fchown(stream.fileno(),*owner)
        stream.write(data);stream.flush();os.fsync(stream.fileno())
    sync_directory(path.parent)


def signer_account():
    try:record=pwd.getpwnam('recover-rollback')
    except KeyError:
        subprocess.run(['/usr/sbin/useradd','--system','--user-group','--no-create-home',
                        '--home-dir','/nonexistent','--shell','/usr/sbin/nologin','recover-rollback'],
                       check=True,capture_output=True,timeout=15)
        record=pwd.getpwnam('recover-rollback')
    # The original installer creates this locked service identity with its
    # dedicated state directory as home. Reuse that exact profile without
    # changing the account. provision() independently rejects any existing
    # state and verifies its protected parent before this function is called.
    if (record.pw_uid<100 or record.pw_gid<100 or
            record.pw_dir not in ('/nonexistent','/var/lib/recover-rollback') or
            record.pw_shell not in ('/usr/sbin/nologin','/sbin/nologin') or
            set(os.getgrouplist(record.pw_name,record.pw_gid))!={record.pw_gid}):
        raise PermissionError('dedicated non-login signer identity required')
    locked=subprocess.run(['/usr/bin/passwd','-S','recover-rollback'],capture_output=True,text=True,timeout=5,check=True)
    if locked.stdout.split()[1]!='L':raise PermissionError('locked signer account required')
    processes=subprocess.run(['/usr/bin/ps','-u',str(record.pw_uid),'-o','pid='],capture_output=True,text=True,timeout=5)
    if processes.stdout.strip():raise PermissionError('existing signer processes require separate review')
    return record


def seed(state,uid,gid):
    """Private material is generated/read only after dropping to signer UID."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    import approval_intent,approval_execution,approval_webauthn
    from passkey_store import CredentialStore
    from enrollment_store import initialize_enrollment
    reader,writer=os.pipe();child=os.fork()
    if child==0:
        os.close(reader)
        try:
            os.setgroups([gid]);os.setgid(gid);os.setuid(uid)
            os.environ.clear();os.environ.update(PATH='/usr/bin:/bin',HOME='/nonexistent',LANG='C.UTF-8')
            os.umask(0o077)
            key=Ed25519PrivateKey.generate()
            write_new(state/'signing.key',key.private_bytes_raw(),0o600)
            # Derive the public evidence from the actual protected private file.
            from approval_rollback_service import protected_read
            actual=Ed25519PrivateKey.from_private_bytes(protected_read(state/'signing.key',uid,0o600,32))
            database=state/'approvals.sqlite';write_new(database,b'',0o600)
            with sqlite3.connect(database) as db:
                approval_intent.initialize(db);approval_execution.initialize(db)
                CredentialStore(db);approval_webauthn.initialize(db);initialize_enrollment(db)
                if db.execute('PRAGMA quick_check').fetchone()!=('ok',):raise ValueError('new signer ledger integrity')
                for table in ('credentials','recorded_approvals','admin_intents','execution_claims'):
                    if db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]!=0:raise ValueError('empty production ledger required')
            fd=os.open(database,os.O_RDONLY|os.O_NOFOLLOW)
            try:os.fsync(fd)
            finally:os.close(fd)
            sync_directory(state)
            os.write(writer,actual.public_key().public_bytes_raw());os.close(writer);os._exit(0)
        except BaseException:os._exit(1)
    os.close(writer)
    import select,time,signal
    status=None;public=b''
    try:
        if not select.select([reader],[],[],30)[0]:raise TimeoutError('signer initialization unconfirmed')
        public=os.read(reader,33)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            done,observed=os.waitpid(child,os.WNOHANG)
            if done:status=observed;break
            time.sleep(.02)
    finally:
        os.close(reader)
        if status is None:
            try:os.kill(child,signal.SIGTERM)
            except ProcessLookupError:pass
            _,status=os.waitpid(child,0)
    if os.waitstatus_to_exitcode(status)!=0 or len(public)!=32:
        raise RuntimeError('signer initialization incomplete; preserve private state for review')
    return public


def provision(candidate,archive,manifest,signature,release_key,key_pin,commit,target,operator,*,
              state=Path('/var/lib/recover-rollback'),config=Path('/etc/recover-rollback'),
              public_path=Path('/etc/recover-admin-v2/rollback.pub'),account=signer_account):
    if os.geteuid()!=0:raise PermissionError('authenticated root maintenance required')
    if hashlib.sha256(release_key).hexdigest()!=key_pin:raise PermissionError('independent release key pin mismatch')
    spec,_=unpack(archive,manifest,signature,release_key)
    if spec['commit']!=commit or spec['target']!=target:raise PermissionError('unapproved signer package or VM')
    if inventory(candidate,spec['package_sha256'])[0]!=commit:raise PermissionError('candidate differs from signed release')
    if not isinstance(operator,str) or not 1<=len(operator)<=200:raise ValueError('configured owner required')
    for path in (state,config,public_path):
        protected_tree(path.parent)
        if os.path.lexists(path):raise FileExistsError('existing trust/state requires independent reconciliation')
    record=account()
    state.mkdir(mode=0o700);state.chmod(0o700);os.chown(state,record.pw_uid,record.pw_gid);sync_directory(state.parent)
    config.mkdir(mode=0o755);config.chmod(0o755);sync_directory(config.parent)
    public=seed(state,record.pw_uid,record.pw_gid)
    if public==release_key:raise PermissionError('distinct independent rollback key required')
    # This policy does not enable authority in connector-authorization.json.
    policy=dict(operators=[operator],allowed_actions=['rollback_bootstrap','rollback_version'],
                rp_id='tradingbot.micirql.com',origin='https://tradingbot.micirql.com')
    write_new(config/'policy.json',canonical(policy),0o644)
    write_new(public_path,public,0o644)
    evidence=dict(provisioned=True,commit=commit,target=target,signer_uid=record.pw_uid,
                  public_key_sha256=hashlib.sha256(public).hexdigest(),private_key_exported=False,
                  credentials_enrolled=0,approvals_fabricated=False,owner_policy_changed=False,
                  services_started=False,ssh_access_created=False)
    # Parent writes only public evidence; private key was never returned to it.
    write_new(state/'provisioned.json',canonical(evidence),0o600,owner=(record.pw_uid,record.pw_gid))
    return evidence


def main():
    import argparse
    from vm_release import trusted
    from install_shell_operations import metadata_target
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('candidate','archive','manifest','signature'):parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--approved-revision',required=True);parser.add_argument('--release-key-sha256',required=True)
    args=parser.parse_args()
    control=json.loads(regular(trusted(Path('/etc/recover-admin-v2/control.json')),16384))
    from connector_authorization import load
    grant=load(control['operator'])
    if grant is None or 'admin_operation' not in grant['actions']:raise PermissionError('existing authenticated owner scope required')
    result=provision(args.candidate,regular(trusted(args.archive)),regular(trusted(args.manifest),16384),
        regular(trusted(args.signature),64),regular(trusted(Path('/etc/recover-admin-v2/release.pub')),32),
        args.release_key_sha256,args.approved_revision,metadata_target(),control['operator'])
    print(json.dumps(result,sort_keys=True))


if __name__=='__main__':main()
