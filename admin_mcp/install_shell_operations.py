"""Provision reviewed owner shell access. Run only after exact deployment approval.

This installs no SSH access and restarts no services. Existing root IPC units and
the gateway must be installed separately through the signed Admin release flow.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import urllib.request
from shell_binding import validate_policy
from shell_jobs import ROOT
from shell_ledger import Ledger
from vm_release import trusted

BASE=Path('/opt/recover-admin-v2/bootstrap')


def provisioning_authorization(operator,records):
    from connector_authorization import load
    grant=load(operator)
    if grant is not None:
        if 'admin_operation' not in grant['actions']:
            raise PermissionError('shell administration is outside connector authorization')
        return 'authenticated_connector'
    if not any(r['enabled'] and r['operator']==operator for r in records()):
        raise PermissionError('trusted production public passkey required')
    return 'transaction_bound_independent_passkey'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise PermissionError('metadata redirect refused')


def metadata_target():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def read(path):
        request=urllib.request.Request('http://169.254.169.254/computeMetadata/v1/'+path,
                                       headers={'Metadata-Flavor':'Google'})
        with opener.open(request,timeout=3) as response:
            if response.headers.get('Metadata-Flavor')!='Google':raise PermissionError('unverified GCE metadata')
            value=response.read(1025)
        if len(value)>1024:raise ValueError('bounded metadata required')
        return value.decode().strip()
    return dict(project=read('project/project-id'),zone=read('instance/zone').split('/')[-1],
                instance=read('instance/name'),instance_id=read('instance/id'))


def verify_bootstrap(commit, manifest_sha256):
    if not re.fullmatch('[0-9a-f]{40}',commit) or not re.fullmatch('[0-9a-f]{64}',manifest_sha256):
        raise ValueError('exact approved revision and package manifest digest required')
    raw=trusted(BASE/'PACKAGE-SHA256.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=manifest_sha256:raise PermissionError('unapproved bootstrap manifest')
    manifest=json.loads(raw)
    for name,expected in manifest.items():
        path=Path(name)
        if path.is_absolute() or '..' in path.parts:raise ValueError('invalid bootstrap member')
        if hashlib.sha256(trusted(BASE/path).read_bytes()).hexdigest()!=expected:
            raise PermissionError('installed bootstrap differs from reviewed package')
    revision=json.loads(trusted(BASE/'BUILD-REVISION.json').read_bytes())
    if revision!={'commit':commit,'source':'committed_git_objects'}:
        raise PermissionError('bootstrap revision mismatch')
    required={'shell_spec.py','shell_tools.py','shell_binding.py','shell_jobs.py','shell_ledger.py',
              'shell_redaction.py','shell_runtime.py','shell_job_runner.py','host_operations.py',
              'host_passkey.py','vm_control.py','approval_webauthn.py','approval_page.js','BUILD-REVISION.json'}
    if not required.issubset(manifest):raise ValueError('incomplete shell bootstrap package')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--approved-revision',required=True)
    parser.add_argument('--manifest-sha256',required=True)
    parser.add_argument('--reviewed-policy',type=Path,required=True)
    parser.add_argument('--redaction-file',type=Path,action='append',default=[])
    args=parser.parse_args()
    if os.geteuid()!=0:raise PermissionError('root provisioning required')
    verify_bootstrap(args.approved_revision,args.manifest_sha256)
    policy=json.loads(trusted(args.reviewed_policy).read_bytes())
    target=metadata_target()
    if policy.get('target')!=target:raise PermissionError('wrong project or VM')
    # Trusted owner mode must not depend on legacy passkey enrollment. Loading
    # an invalid or wrong-host policy raises; never fall back after that failure.
    from host_operations import Host,configuration,trusted_directory
    control=json.loads(trusted(Path('/etc/recover-admin-v2/control.json')).read_bytes())
    host=Host(configuration());host.operator=control['operator']
    authorization=provisioning_authorization(host.operator,host.records)
    redaction=[]
    for path in args.redaction_file:
        info=trusted(path).stat()
        if info.st_mode&0o077 or info.st_size>65536:raise PermissionError('private redaction input required')
        redaction.append(str(path))
    if len(redaction)>32:raise ValueError('bounded redaction inventory required')
    import pwd
    try:user=pwd.getpwnam('recover-shell')
    except KeyError:
        subprocess.run(['/usr/sbin/useradd','--system','--user-group','--no-create-home',
                        '--home-dir','/nonexistent','--shell','/usr/sbin/nologin','recover-shell'],
                       check=True,capture_output=True)
        user=pwd.getpwnam('recover-shell')
    validate_policy(policy,target,user,os.getgrouplist(user.pw_name,user.pw_gid))
    ROOT.mkdir(mode=0o700,exist_ok=True);trusted_directory(ROOT)
    if ROOT.stat().st_mode&0o077:raise PermissionError('private shell state directory required')
    from install_host_operations import publish
    provision=dict(version=1,target=target,machine_id=Path('/etc/machine-id').read_text().strip(),
                   revision=args.approved_revision,redaction_files=redaction)
    ledger=ROOT/'jobs.sqlite'
    if ledger.exists():trusted(ledger)
    else:
        fd=os.open(ledger,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
    Ledger(ledger).initialize()
    publish(ROOT/'provisioned.json',json.dumps(provision,sort_keys=True).encode())
    publish(Path('/etc/recover-admin-v2/shell.json'),json.dumps(policy,sort_keys=True).encode())
    print(json.dumps(dict(provisioned=True,target=target,revision=args.approved_revision,
                          root_enabled=policy['root_enabled'],authorization=authorization,
                          services_restarted=False,ssh_access_created=False)))


if __name__=='__main__':main()
