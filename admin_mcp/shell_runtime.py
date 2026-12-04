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


def binding(arguments):
    import pwd
    policy,target=configuration()
    user=pwd.getpwnam(policy['user'])
    groups=os.getgrouplist(user.pw_name,user.pw_gid)
    # Socket workers have separate PrivateTmp namespaces. Seal host identities
    # through fixed read-only mounts; the runner opens the original host path.
    cwd=arguments['cwd']
    for prefix,alias in (('/tmp','/run/recover-admin-host-cwd/tmp'),
                         ('/var/tmp','/run/recover-admin-host-cwd/var-tmp')):
        if (cwd==prefix or cwd.startswith(prefix+'/')) and os.path.ismount(alias):
            cwd=alias+cwd[len(prefix):]
            break
    fd=open_cwd(cwd)
    try:return prepare(arguments,policy,target,user,groups,os.fstat(fd))
    finally:os.close(fd)


def capabilities(operator):
    try:
        policy,target=configuration()
        # Exercise all provisioning/identity checks without preparing an effect.
        binding(dict(script=':',cwd='/',identity='user',timeout_seconds='1',output_limit_bytes='1'))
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
