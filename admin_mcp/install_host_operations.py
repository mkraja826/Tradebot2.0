"""Provision the reviewed host controller; never restart a trading/Admin service."""
import argparse
import base64
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
from host_operations import configuration,document,trusted_directory
from host_passkey import HOST,ORIGIN
from vm_release import trusted

BASE=Path('/opt/recover-admin-v2/bootstrap')
DIRECTORY=Path('/etc/recover-admin-v2')
STATE=Path('/var/lib/recover-admin-host')


def publish(path,raw):
    trusted_directory(path.parent)
    temp=path.parent/('.host-install-'+secrets.token_hex(16))
    fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    os.chown(temp,0,0);os.chmod(temp,0o600);os.replace(temp,path)
    fd=os.open(path.parent,os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)


def public_records(control,gateway):
    operator=control['operator']
    for policy in (control['policy'],gateway['policy']):
        if policy['rp_id']!=HOST or policy['origin']!=ORIGIN or operator not in policy['operators']:
            raise ValueError('production operator policy mismatch')
    if operator not in gateway['access']['allowed_subjects']:raise ValueError('production ingress operator mismatch')
    database=Path(gateway['approval_database'])
    if str(database)!='/var/lib/recover-approval/passkeys.sqlite' or control['approval_database']!=str(database):
        raise ValueError('production registry path mismatch')
    from webauthn.helpers import decode_credential_public_key
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('production registry integrity failure')
        result=[]
        for identity,key,count in db.execute('SELECT id,public_key,sign_count FROM credentials WHERE operator=?',(operator,)):
            if type(identity) is not bytes or type(key) is not bytes or type(count) is not int or count<0:
                raise ValueError('invalid production public credential')
            decode_credential_public_key(key)
            encode=lambda raw:base64.urlsafe_b64encode(raw).rstrip(b'=').decode()
            result.append(dict(id=encode(identity),public_key=encode(key),sign_count=count,operator=operator,enabled=True))
    if not result:raise ValueError('production operator not enrolled')
    return sorted(result,key=lambda row:row['id'])


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--reviewed-policy',type=Path,required=True)
    args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('root provisioning required')
    policy=configuration(args.reviewed_policy)
    control=document(DIRECTORY/'control.json');gateway=document(DIRECTORY/'gateway.json')
    if 'admin_operation' not in control['policy']['allowed_actions']:raise PermissionError('administrative execution disabled')
    records=public_records(control,gateway)
    target=DIRECTORY/'host-operators.json'
    if target.exists():
        old={r['id']:r for r in document(target)['credentials']}
        for row in records:
            if row['id'] in old:
                prior=old[row['id']]
                if prior['public_key']!=row['public_key'] or prior['operator']!=row['operator']:raise ValueError('trusted public binding changed')
                row['enabled']=prior.get('enabled') is True
    for path in (STATE,STATE/'artifacts'):
        path.mkdir(exist_ok=True,mode=0o700);trusted_directory(path);os.chmod(path,0o700)
    publish(target,json.dumps(dict(credentials=records),sort_keys=True).encode())
    publish(DIRECTORY/'host-operations.json',json.dumps(policy,sort_keys=True).encode())
    installed={}
    for name in ('recover-admin-host.socket','recover-admin-host@.service'):
        source=trusted(BASE/'systemd'/name);raw=source.read_bytes();destination=Path('/etc/systemd/system')/name
        fd=os.open(destination,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o644)
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.chown(destination,0,0);os.chmod(destination,0o644);installed[name]=hashlib.sha256(raw).hexdigest()
    subprocess.run(['systemd-analyze','verify',*[str(Path('/etc/systemd/system')/name) for name in installed]],check=True,capture_output=True)
    subprocess.run(['systemctl','daemon-reload'],check=True,capture_output=True)
    subprocess.run(['systemctl','enable','--now','recover-admin-host.socket'],check=True,capture_output=True)
    print(json.dumps(dict(public_credentials=len(records),units=policy['units'],configurations=sorted(policy['configurations']),
        databases=sorted(policy['databases']),cleanup_profiles=sorted(policy['cleanup']),installed_unit_sha256=installed,
        production_registry_opened_read_only=True,gateway_bootstrap_alignment_required=True,
        trading_services_modified=False,admin_services_restarted=False,tunnel_modified=False)))


if __name__=='__main__':main()
