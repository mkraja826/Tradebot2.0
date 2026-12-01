"""Fixed root-owned entrypoint for one approved systemd shell job.

Never log exception text or raw output. ExecStopPost finalizes interrupted jobs.
"""
import json
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys

# -I intentionally excludes the script directory from sys.path. Import only the
# root-owned bootstrap directory, never cwd or the operations source checkout.
if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from shell_binding import digest, open_cwd, verify_cwd
from shell_jobs import Jobs, ROOT, unit, boot_identity
from shell_redaction import OutputFilter
from shell_spec import validate, script_digest


def secret_values(root):
    """Load configured secret values privately; no values enter receipts/env."""
    from vm_release import trusted
    config=json.loads(trusted(root/'provisioned.json').read_bytes())
    paths=config.get('redaction_files',[])
    if type(paths) is not list or len(paths)>32 or any(type(p) is not str for p in paths):
        raise ValueError('invalid private redaction inventory')
    values=[]
    for name in paths:
        path=trusted(Path(name));info=path.stat()
        if info.st_mode & 0o077 or info.st_size>65536:
            raise PermissionError('private bounded redaction file required')
        raw=path.read_text(encoding='utf-8')
        try:
            document=json.loads(raw)
        except ValueError:
            document=None
        if type(document) is dict:
            values.extend(v for v in document.values() if type(v) is str and v)
        else:
            for line in raw.splitlines():
                if line.strip() and not line.lstrip().startswith('#') and '=' in line:
                    value=line.split('=',1)[1].strip().strip('\"\'')
                    if value:values.append(value)
    return values


def private_output(path):
    return os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),'wb',buffering=0)


def collect(process, outputs, filters, output_limit):
    """Drain both pipes even after the storage cap; never persist raw bytes."""
    remaining={'stdout':output_limit,'stderr':output_limit}
    selector=selectors.DefaultSelector()
    for name,pipe in (('stdout',process.stdout),('stderr',process.stderr)):
        os.set_blocking(pipe.fileno(),False)
        selector.register(pipe,selectors.EVENT_READ,name)
    try:
        while selector.get_map():
            for key,_ in selector.select(timeout=1):
                name=key.data
                chunk=os.read(key.fd,4096)
                safe=filters[name].feed(chunk,final=not chunk)
                retained=safe[:remaining[name]]
                if retained:
                    outputs[name].write(retained)
                    remaining[name]-=len(retained)
                if not chunk:
                    selector.unregister(key.fileobj)
                    key.fileobj.close()
    finally:
        selector.close()
    return process.wait()


def run(job_id, root=ROOT):
    from vm_release import trusted
    unit(job_id)
    sealed=json.loads(trusted(Path(root)/(job_id+'.json')).read_bytes())
    jobs=Jobs(sealed['operator'],root).protected()
    sealed=jobs.binding(job_id)
    if sealed['boot_id']!=boot_identity():raise PermissionError('shell job belongs to an earlier boot')
    args=validate('shell_run',sealed['arguments'])
    if script_digest(args)!=sealed['script_sha256']:
        raise PermissionError('approved script digest mismatch')
    from shell_runtime import binding
    current=binding(args)
    if any(sealed.get(key)!=value for key,value in current.items()):
        raise PermissionError('shell policy or execution identity changed')
    descriptor=open_cwd(args['cwd'])
    script_fd=None
    outputs={}
    try:
        verify_cwd(sealed,descriptor)
        # The exact UTF-8 script is supplied through an inherited read-only fd.
        # memfd seals prevent either identity from altering bytes after approval.
        import fcntl
        script_fd=os.memfd_create('approved-shell-script',os.MFD_ALLOW_SEALING)
        script=args['script'].encode('utf-8')
        cursor=0
        while cursor<len(script):cursor+=os.write(script_fd,script[cursor:])
        os.lseek(script_fd,0,os.SEEK_SET)
        fcntl.fcntl(script_fd,fcntl.F_ADD_SEALS,
                    fcntl.F_SEAL_WRITE|fcntl.F_SEAL_GROW|fcntl.F_SEAL_SHRINK|fcntl.F_SEAL_SEAL)
        values=secret_values(Path(root))
        filters={name:OutputFilter(values) for name in ('stdout','stderr')}
        for name in filters:outputs[name]=private_output(Path(root)/(job_id+'.'+name))
        jobs.ledger.start(job_id,jobs.operator,digest(sealed))
        identity=sealed['identity']

        def child_identity():
            os.fchdir(descriptor)
            os.setgroups(identity['groups'])
            os.setgid(identity['gid'])
            os.setuid(identity['uid'])
            if identity['uid']!=0:
                # A normal user job may not regain root through setuid/sudo.
                import ctypes
                if ctypes.CDLL(None,use_errno=True).prctl(38,1,0,0,0)!=0:
                    raise PermissionError('cannot enforce no_new_privs')

        process=subprocess.Popen(['/bin/bash','--noprofile','--norc','/proc/self/fd/'+str(script_fd)],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            env=sealed['environment'],preexec_fn=child_identity,pass_fds=(descriptor,script_fd))
        code=collect(process,outputs,filters,int(args['output_limit_bytes']))
        for output in outputs.values():os.fsync(output.fileno())
        jobs.ledger.finish(job_id,jobs.operator,'succeeded' if code==0 else 'failed',code,'process_exit')
    finally:
        os.close(descriptor)
        if script_fd is not None:os.close(script_fd)
        for output in outputs.values():output.close()


def finalize(job_id, root=ROOT):
    from vm_release import trusted
    unit(job_id)
    sealed=json.loads(trusted(Path(root)/(job_id+'.json')).read_bytes())
    jobs=Jobs(sealed['operator'],root).protected()
    jobs.binding(job_id)
    row=jobs.ledger.status(job_id,jobs.operator)
    if row['status'] not in ('queued','running'):return
    result=os.environ.get('SERVICE_RESULT','unknown')
    if result=='timeout':status,reason='timed_out','systemd_timeout'
    elif row['cancel_requested_at'] is not None:status,reason='cancelled','owner_cancelled'
    else:status,reason='interrupted','runner_interrupted'
    jobs.ledger.finish(job_id,jobs.operator,status,reason=reason)


def main():
    if os.geteuid()!=0 or len(sys.argv)!=3 or sys.argv[1] not in ('run','finalize'):
        raise PermissionError('fixed root shell job entrypoint required')
    {'run':run,'finalize':finalize}[sys.argv[1]](sys.argv[2])


if __name__=='__main__':
    try:main()
    except Exception:
        # systemd gets an exit code; raw commands, secrets and exception messages
        # never reach the service journal. ExecStopPost persists uncertainty.
        sys.exit(1)
