"""Load the root-provisioned shell policy; never trust caller VM/uid claims."""
import json
import os
from pathlib import Path
from shell_binding import prepare, open_cwd
from shell_jobs import Jobs, ROOT

POLICY=Path('/etc/recover-admin-v2/shell.json')


def configuration():
    from vm_release import trusted
    policy=json.loads(trusted(POLICY).read_bytes())
    provisioned=json.loads(trusted(ROOT/'provisioned.json').read_bytes())
    # Provisioning records independently queried GCE identity plus the host's
    # machine-id. Root IPC's PrivateNetwork does not permit metadata HTTP here.
    machine=Path('/etc/machine-id').read_text().strip()
    if (not machine or provisioned.get('machine_id')!=machine or
            provisioned.get('target')!=policy.get('target')):
        raise PermissionError('shell provisioning belongs to another host')
    return policy,provisioned['target']


# Existing host socket worker has PrivateTmp and fixed read-only aliases.
# The job runner itself resolves the original path, never the worker alias.
_HOST_CWD_ALIASES = (('/tmp','/run/recover-admin-host-cwd/tmp'),
                     ('/var/tmp','/run/recover-admin-host-cwd/var-tmp'))


def _readonly_mount(alias):
    # Linux mountinfo detects bind mounts even on the same filesystem,
    # unlike os.path.ismount. Reject stacked/ambiguous or writable mounts.
    with open('/proc/self/mountinfo', 'r', encoding='ascii', errors='replace') as stream:
        raw=stream.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:
        raise PermissionError('bounded mount inventory required')
    entries=[line.split() for line in raw.splitlines()]
    options=[fields[5].split(',') for fields in entries
             if len(fields)>6 and fields[4]==alias]
    return len(options)==1 and 'ro' in options[0] and 'rw' not in options[0]


def _worker_cwd(cwd):
    for prefix,alias in _HOST_CWD_ALIASES:
        if cwd==prefix or cwd.startswith(prefix+'/'):
            if not _readonly_mount(alias):
                raise PermissionError('reviewed read-only host cwd mount unavailable')
            return alias+cwd[len(prefix):]
    return cwd


def binding(arguments, *, host_worker=False):
    import pwd
    from shell_spec import validate
    arguments=validate('shell_run',arguments)
    policy,target=configuration()
    user=pwd.getpwnam(policy['user'])
    groups=os.getgrouplist(user.pw_name,user.pw_gid)
    cwd=_worker_cwd(arguments['cwd']) if host_worker else arguments['cwd']
    fd=open_cwd(cwd)
    try:
        if cwd!=arguments['cwd'] and not os.fstatvfs(fd).f_flag & os.ST_RDONLY:
            raise PermissionError('host cwd alias is not read-only')
        return prepare(arguments,policy,target,user,groups,os.fstat(fd))
    finally:os.close(fd)


def capabilities(operator):
    try:
        policy,target=configuration()
        # Exercise all provisioning/identity checks without preparing an effect.
        binding(dict(script=':',cwd='/',identity='user',timeout_seconds='1',output_limit_bytes='1'),host_worker=True)
        Jobs(operator).protected()
        from connector_authorization import load
        mode='authenticated_connector' if load(operator) is not None else 'transaction_bound_independent_passkey'
        return dict(provisioned=True,target=target,user='recover-shell',root_enabled=policy['root_enabled'],
                    command_allowlist=False,approval=mode,
                    maximum_timeout_seconds=policy['maximum_timeout_seconds'],
                    maximum_output_bytes_per_stream=policy['maximum_output_bytes'],
                    cancellation_scope='job_systemd_control_group',execution_effect='none')
    except (OSError,ValueError,KeyError,PermissionError):
        return dict(provisioned=False,root_enabled=False,execution_effect='none')
