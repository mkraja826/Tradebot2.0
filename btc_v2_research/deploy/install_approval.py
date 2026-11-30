"""Root-only provisioning of the isolated BTC UI; never edits Admin or tunnel.

Copies only existing enrolled public verifier material, with policy consistency
checks and read-only SQLite access. No API credential or activation grant access.
"""
import argparse
import grp
import json
import os
from pathlib import Path
import pwd
import sqlite3
import subprocess
import sys
import secrets
import time
import urllib.request
import urllib.error

from btc_v2_research.demo_activation import secure_document, secure_parents, b64, digest, RP_ID, ORIGIN


def configure_directory(directory, group='recoverbtcv3'):
    # Both BTC UIDs need traversal to their separately group-readable public
    # configurations. No group write; private env/ledger files remain root0600.
    secure_parents(directory/'operator-passkeys.json')
    os.chown(directory,0,grp.getgrnam(group).gr_gid)
    os.chmod(directory,0o750)


def write(path, document, group, mode=0o640):
    secure_parents(path)
    temporary=path.parent/(".approval-install-"+secrets.token_hex(12))
    fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(json.dumps(document,sort_keys=True).encode());stream.flush();os.fsync(stream.fileno())
    os.chown(temporary,0,grp.getgrnam(group).gr_gid);os.chmod(temporary,mode);os.replace(temporary,path)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--expected-revision",required=True)
    args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError("root_provisioning_required")
    root=Path('/opt/recover-btc-v3/current').resolve()
    if secure_document(root/'revision.json')['commit']!=args.expected_revision:
        raise ValueError("installed_revision_mismatch")
    directory=Path('/etc/recover-btc-v3');secure_parents(directory/'operator-passkeys.json')
    if (directory/'activation.json').exists():raise PermissionError("installation_requires_disabled_transmission")
    gateway=secure_document('/etc/recover-admin-v2/gateway.json')
    control=secure_document('/etc/recover-admin-v2/control.json')
    operator=control['operator'];policy=gateway['policy'];access=gateway['access']
    if (policy['rp_id']!=RP_ID or policy['origin']!=ORIGIN or control['policy']['rp_id']!=RP_ID
            or control['policy']['origin']!=ORIGIN or operator not in policy['operators']
            or operator not in control['policy']['operators'] or operator not in access['allowed_subjects']):
        raise ValueError("operator_identity_policy_mismatch")
    database=Path(gateway['approval_database'])
    if database!=Path('/var/lib/recover-approval/passkeys.sqlite'):raise ValueError("unreviewed_registry_path")
    from webauthn.helpers import decode_credential_public_key
    def enrolled():
        with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
            db.execute('PRAGMA query_only=ON')
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError("registry_integrity_failed")
            records=[]
            for identity,key,count in db.execute('SELECT id,public_key,sign_count FROM credentials WHERE operator=?',(operator,)):
                if not isinstance(identity,bytes) or not isinstance(key,bytes) or type(count) is not int or count<0:
                    raise ValueError("invalid_enrolled_public_credential")
                decode_credential_public_key(key)
                records.append(dict(id=b64(identity),public_key=b64(key),operator=operator,sign_count=count,enabled=True))
            if not records:raise ValueError("operator_not_enrolled")
            return sorted(records,key=lambda r:r['id'])
    records=enrolled();source_digest=digest(records)
    public_path=directory/'operator-passkeys.json'
    if public_path.exists():
        old={r['id']:r for r in secure_document(public_path)['credentials']}
        for record in records:
            prior=old.get(record['id'])
            if prior:
                if prior['public_key']!=record['public_key'] or prior['operator']!=record['operator']:
                    raise ValueError("existing_public_binding_changed")
                record['enabled']=prior.get('enabled') is True
    try:pwd.getpwnam('recoverbtcapproval')
    except KeyError:subprocess.run(['useradd','--system','--user-group','--home-dir','/nonexistent',
                                  '--no-create-home','--shell','/usr/sbin/nologin','recoverbtcapproval'],check=True,capture_output=True)
    configure_directory(directory)
    write(public_path,dict(credentials=records,provenance=dict(source='existing_admin_registry_read_only',
        public_record_sha256=source_digest,operator_policy_match=True,rp_id=RP_ID,origin=ORIGIN)),'recoverbtcv3')
    identity=secure_document(directory/'account-evidence.json')
    write(directory/'approval-web.json',dict(revision=args.expected_revision,account=identity['btc_id'],
        rp_id=RP_ID,origin=ORIGIN,access=dict(issuer=access['issuer'],audience=access['audience'],
        allowed_subjects=[operator])),'recoverbtcapproval')
    review=directory/'activation-review.json'
    if review.exists():
        secure_document(review);os.chown(review,0,grp.getgrnam('recoverbtcapproval').gr_gid);os.chmod(review,0o640)
    if digest(enrolled())!=source_digest:raise ValueError("enrollment_changed_during_provisioning")
    unit=root/'btc_v2_research/deploy/recover-btc-v3-approval.service'
    destination=Path('/etc/systemd/system/recover-btc-v3-approval.service')
    destination.write_bytes(unit.read_bytes());os.chown(destination,0,0);os.chmod(destination,0o644)
    subprocess.run(['systemd-analyze','verify',str(destination)],check=True,capture_output=True)
    subprocess.run(['systemctl','daemon-reload'],check=True,capture_output=True)
    subprocess.run(['systemctl','enable','recover-btc-v3-approval.service'],check=True,capture_output=True)
    subprocess.run(['systemctl','restart','recover-btc-v3-approval.service'],check=True,capture_output=True)
    reachable=False
    for _ in range(20):
        try:
            urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:18769/btc/approve',
                headers={'Host':RP_ID}),timeout=2).close()
            raise RuntimeError('unauthenticated_approval_access_not_denied')
        except urllib.error.HTTPError as ex:
            if ex.code!=403:raise RuntimeError('unexpected_approval_probe_status') from None
            reachable=True;break
        except urllib.error.URLError:time.sleep(0.25)
    if not reachable:raise RuntimeError('approval_service_not_listening')
    print(json.dumps(dict(public_credentials_provisioned=len(records),source_registry_unchanged=True,
        public_verifier_mode='0640',approval_service='recover-btc-v3-approval.service',
        bind='127.0.0.1:18769',admin_modified=False,tunnel_modified=False,transmission_enabled=False)))


if __name__=='__main__':main()
