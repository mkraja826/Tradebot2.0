"""Root-side asynchronous dispatch. Only Host.execute may call launch/cancel.

Passkey verification and the root claim must precede this module's mutations.
No network listener, SSH key, sudo rule or automatic replay is installed here.
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import time
from shell_binding import digest
from shell_ledger import Ledger, ID

ROOT = Path('/var/lib/recover-admin-shell')
PYTHON = '/opt/recover-admin-v2/venv/bin/python'
RUNNER = '/opt/recover-admin-v2/bootstrap/shell_job_runner.py'


def boot_identity():
    value=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    if len(value)!=36:raise ValueError('host boot identity unavailable')
    return value


def unit(job_id):
    if type(job_id) is not str or not ID.fullmatch(job_id):
        raise ValueError('invalid shell job identity')
    return 'recover-admin-shell-'+job_id+'.service'


def dispatch_argv(job_id, timeout_seconds):
    if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 604800:
        raise ValueError('bounded runtime required')
    return ['/usr/bin/systemd-run','--quiet','--unit='+unit(job_id),'--service-type=exec',
            '--property=User=root','--property=Group=root','--property=UMask=0077',
            '--property=KillMode=control-group','--property=TimeoutStopSec=5',
            '--property=RuntimeMaxSec='+str(timeout_seconds),
            '--property=StandardOutput=null','--property=StandardError=null',
            '--property=ExecStopPost='+PYTHON+' -I -B '+RUNNER+' finalize '+job_id,
            '--',PYTHON,'-I','-B',RUNNER,'run',job_id]


def command(argv):
    # Never return subprocess text: systemd errors may contain sensitive paths.
    result=subprocess.run(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,timeout=20,check=False,
                          env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','HOME':'/nonexistent'})
    if result.returncode:
        raise RuntimeError('shell service operation unconfirmed')
    return result.stdout


class Jobs:
    def __init__(self, operator, root=ROOT, run=command):
        self.root=Path(root)
        self.operator=operator
        self.run=run
        self.ledger=Ledger(self.root/'jobs.sqlite')

    def protected(self):
        from vm_release import trusted
        # trusted() requires a regular final entry, so inspect the directory via
        # a root-owned sentinel and all ancestors before opening the database.
        trusted(self.root/'provisioned.json')
        trusted(self.root/'jobs.sqlite')
        return self

    def binding(self, job_id):
        from vm_release import trusted
        unit(job_id)
        data=json.loads(trusted(self.root/(job_id+'.json')).read_bytes())
        row=self.ledger.status(job_id,self.operator)
        if data.get('operator')!=self.operator or digest(data)!=row['spec_digest']:
            raise PermissionError('shell job binding changed')
        return data

    def launch(self, job_id, request_id, fingerprint, binding):
        self.protected()
        unit(job_id)
        sealed=dict(binding,operator=self.operator,request_id=request_id,fingerprint=fingerprint,
                    job_id=job_id,boot_id=boot_identity())
        raw=json.dumps(sealed,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
        # O_EXCL prevents an existing sealed script from being replaced. No raw
        # script is placed in argv, journals, MCP output or the receipt database.
        fd=os.open(self.root/(job_id+'.json'),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        self.ledger.claim(job_id,request_id,fingerprint,self.operator,digest(sealed),
                          binding['arguments']['identity'],digest(binding['target']))
        try:
            self.run(dispatch_argv(job_id,int(binding['arguments']['timeout_seconds'])))
        except Exception:
            # A timed-out bus reply does not prove launch failed. Leave queued:
            # the runner may still claim it. Never dispatch this request again.
            return dict(status='failed',execution_effect='shell_dispatch_unconfirmed',job_id=job_id,
                        receipt_recorded=True,retry_permitted=False)
        return dict(status='succeeded',execution_effect='shell_job_dispatched',job_id=job_id,
                    receipt_recorded=True,completion_verified=False)

    def cancel_plan(self, job_id):
        self.protected()
        row=self.ledger.status(job_id,self.operator)
        if row['status'] not in ('queued','running') or row['cancel_requested_at'] is not None:
            raise PermissionError('shell job no longer cancellable')
        return dict(job_id=job_id,unit=unit(job_id),spec_digest=row['spec_digest'])

    def cancel(self, job_id):
        plan=self.cancel_plan(job_id)
        self.ledger.request_cancel(job_id,self.operator,plan['spec_digest'])
        self.run(['/usr/bin/systemctl','stop','--',unit(job_id)])
        # The runner/finalizer records the actual terminal state. stop's success
        # alone is not evidence that the command had no external effects.
        return dict(status='succeeded',execution_effect='shell_cancel_requested',job_id=job_id,
                    completion_verified=False)

    def status(self, job_id):
        self.protected()
        row=self.ledger.status(job_id,self.operator)
        if row['status'] not in ('queued','running'):return row
        sealed=self.binding(job_id)
        if sealed['boot_id']!=boot_identity():
            state='interrupted' if row['started_at'] is not None else 'unknown'
            try:self.ledger.finish(job_id,self.operator,state,reason='host_rebooted')
            except PermissionError:pass # Runner/finalizer may have won the CAS.
            return self.ledger.status(job_id,self.operator)
        try:
            raw=self.run(['/usr/bin/systemctl','show','--property=LoadState,ActiveState','--',unit(job_id)])
            if len(raw)>4096:raise ValueError('unbounded unit state')
            state=dict(line.split('=',1) for line in raw.decode().splitlines() if '=' in line)
            missing=state.get('LoadState')=='not-found'
            terminal=state.get('ActiveState') in ('inactive','failed')
            if (row['status']=='running' and (missing or terminal) or
                    row['status']=='queued' and missing and time.time()-row['claimed_at']>30):
                outcome='interrupted' if row['started_at'] is not None else 'unknown'
                try:self.ledger.finish(job_id,self.operator,outcome,reason='unit_disappeared')
                except PermissionError:pass
        except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
            pass # Failed observation never proves a process stopped.
        return self.ledger.status(job_id,self.operator)

    def history(self, before=None, limit=5):
        self.protected()
        # Keep the complete IPC envelope under its 8192-byte limit.
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError('at most five shell receipts per page')
        return self.ledger.history(self.operator,before,limit)

    def output(self, job_id, stream, offset=0, limit=2048):
        self.protected()
        row=self.ledger.status(job_id,self.operator)
        if stream not in ('stdout','stderr') or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=2048:
            raise ValueError('bounded output page required')
        from vm_release import trusted
        path=self.root/(job_id+'.'+stream)
        try:
            with trusted(path).open('rb') as source:
                source.seek(offset);data=source.read(limit)
                size=os.fstat(source.fileno()).st_size
        except FileNotFoundError:
            data=b'';size=0
        return dict(job_id=job_id,stream=stream,encoding='base64',data=base64.b64encode(data).decode(),
                    offset=offset,next_offset=offset+len(data),available_bytes=size,
                    terminal=row['status'] not in ('queued','running'),redacted=True)
