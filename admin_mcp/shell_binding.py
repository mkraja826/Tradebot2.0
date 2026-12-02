"""Immutable shell launch bindings, independent of the MCP caller's identity.

Production callers supply a protected policy and independently observed VM
identity. No VM identity or uid supplied by a tool caller is trusted here.
"""
import hashlib
import json
import os
import stat
from shell_spec import validate, script_digest


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),
                                    ensure_ascii=True,allow_nan=False).encode()).hexdigest()


def open_cwd(path, *, root_fd=None):
    """Walk from / with no symlink traversal and return the pinned directory fd."""
    fd = (os.dup(root_fd) if root_fd is not None else
          os.open('/',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC))
    try:
        for part in path.split('/')[1:]:
            if not part:
                continue
            child = os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def validate_policy(policy, observed_target, user_record, supplementary_groups):
    if type(policy) is not dict or set(policy) != {'version','enabled','root_enabled','target','user','maximum_timeout_seconds','maximum_output_bytes'}:
        raise ValueError('exact shell policy required')
    if policy['version'] != 1 or policy['enabled'] is not True or type(policy['root_enabled']) is not bool:
        raise PermissionError('shell administration not provisioned')
    target=policy['target']
    if (type(target) is not dict or set(target) != {'project','zone','instance','instance_id'} or
            any(type(v) is not str or not v or len(v)>128 for v in target.values()) or
            target != observed_target):
        raise PermissionError('shell target VM mismatch')
    if policy['user'] != 'recover-shell' or user_record.pw_name != policy['user']:
        raise PermissionError('dedicated shell identity required')
    if user_record.pw_uid < 100 or user_record.pw_gid < 100 or set(supplementary_groups) != {user_record.pw_gid}:
        raise PermissionError('shell identity must have only its dedicated group')
    for field,maximum in (('maximum_timeout_seconds',604800),('maximum_output_bytes',1048576)):
        if type(policy[field]) is not int or not 1 <= policy[field] <= maximum:
            raise ValueError('bounded shell policy required')
    return dict(uid=user_record.pw_uid,gid=user_record.pw_gid,groups=[user_record.pw_gid])


def prepare(arguments, policy, observed_target, user_record, supplementary_groups, cwd_info):
    validate('shell_run',arguments)
    user=validate_policy(policy,observed_target,user_record,supplementary_groups)
    if arguments['identity']=='root' and not policy['root_enabled']:
        raise PermissionError('owner-approved root execution not provisioned')
    if (int(arguments['timeout_seconds'])>policy['maximum_timeout_seconds'] or
            int(arguments['output_limit_bytes'])>policy['maximum_output_bytes']):
        raise PermissionError('shell request exceeds provisioned resources')
    if not stat.S_ISDIR(cwd_info.st_mode):
        raise ValueError('working directory required')
    identity=dict(uid=0,gid=0,groups=[]) if arguments['identity']=='root' else user
    return dict(version=1,arguments=dict(arguments),script_sha256=script_digest(arguments),
                target=dict(observed_target),policy_sha256=digest(policy),identity=identity,
                cwd=dict(device=cwd_info.st_dev,inode=cwd_info.st_ino),
                executable='/bin/bash',argv=['/bin/bash','--noprofile','--norc'],
                environment=dict(PATH='/usr/sbin:/usr/bin:/sbin:/bin',LANG='C.UTF-8',
                                 HOME='/root' if arguments['identity']=='root' else '/nonexistent'))


def verify_cwd(binding, descriptor):
    info=os.fstat(descriptor)
    if not stat.S_ISDIR(info.st_mode) or binding['cwd'] != dict(device=info.st_dev,inode=info.st_ino):
        raise PermissionError('working directory changed; fresh approval required')
