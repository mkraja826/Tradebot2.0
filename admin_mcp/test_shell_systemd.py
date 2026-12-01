"""Disposable-host real systemd lifecycle tests, explicitly opt-in.

The fixture supplies a prepared binding instead of a production approval. Real
approval cryptography is tested separately in test_shell_passkey.py.
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from shell_binding import prepare
from shell_jobs import Jobs,command,unit
from shell_ledger import Ledger


ENABLED=(sys.platform=='linux' and os.geteuid()==0 and os.environ.get('RECOVER_SHELL_SYSTEMD_TESTS')=='1')


@unittest.skipUnless(ENABLED,'opt-in disposable root systemd host required')
class SystemdShellTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='recover-shell-test-',dir='/var/lib')
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.jobs=Jobs('fixture-owner',self.root)
        (self.root/'provisioned.json').write_text('{}');(self.root/'provisioned.json').chmod(0o600)
        (self.root/'jobs.sqlite').touch(mode=0o600);self.jobs.ledger.initialize()
        self.wrapper=self.root/'fixture-runner.py'
        source=str(Path(__file__).resolve().parent)
        self.wrapper.write_text('import sys,json\nfrom pathlib import Path\n'
            f'sys.path.insert(0,{source!r})\n'
            'import shell_job_runner as runner\nimport shell_runtime\n'
            f'root=Path({str(self.root)!r})\n'
            'sealed=json.loads((root/(sys.argv[2]+".json")).read_bytes())\n'
            'core={k:v for k,v in sealed.items() if k not in ("operator","request_id","fingerprint","job_id","boot_id")}\n'
            'shell_runtime.binding=lambda args:core\n'
            '{"run":runner.run,"finalize":runner.finalize}[sys.argv[1]](sys.argv[2],root)\n')
        self.wrapper.chmod(0o600)
        self.units=[]
        self.addCleanup(self.cleanup_units)
        self.addCleanup(patch.stopall)
        patch('shell_jobs.PYTHON',sys.executable).start()
        patch('shell_jobs.RUNNER',str(self.wrapper)).start()

    def cleanup_units(self):
        for name in self.units:
            subprocess.run(['/usr/bin/systemctl','stop','--',name],capture_output=True)
            subprocess.run(['/usr/bin/systemctl','reset-failed','--',name],capture_output=True)

    def launch(self,script,identity='root',timeout=30):
        import uuid
        job=uuid.uuid4().hex
        target=dict(project='disposable',zone='fixture',instance='test',instance_id='1')
        policy=dict(version=1,enabled=True,root_enabled=True,target=target,user='recover-shell',
                    maximum_timeout_seconds=300,maximum_output_bytes=65536)
        args=dict(script=script,cwd='/',identity=identity,timeout_seconds=str(timeout),output_limit_bytes='4096')
        user=SimpleNamespace(pw_name='recover-shell',pw_uid=65534,pw_gid=65534)
        binding=prepare(args,policy,target,user,[65534],Path('/').stat())
        self.units.append(unit(job))
        result=self.jobs.launch(job,job*2,'a'*64,binding)
        self.assertEqual(result['execution_effect'],'shell_job_dispatched',result)
        return job

    def wait(self,job,terminal=True):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            row=self.jobs.status(job)
            if (row['status'] not in ('queued','running'))==terminal:return row
            time.sleep(.1)
        self.fail('expected shell lifecycle state not reached: '+str(row))

    def test_normal_root_multiline_and_durable_output(self):
        for identity,uid in (('user',65534),('root',0)):
            job=self.launch('id -u\nprintf "error\\n" >&2\nexit 7\n',identity)
            row=self.wait(job)
            self.assertEqual((row['status'],row['exit_code']),('failed',7))
            output=self.jobs.output(job,'stdout')
            self.assertEqual(base64.b64decode(output['data']),str(uid).encode()+b'\n')
            self.assertEqual(base64.b64decode(self.jobs.output(job,'stderr')['data']),b'error\n')
            self.assertEqual(Ledger(self.root/'jobs.sqlite').status(job,'fixture-owner'),row)

    def test_async_cancellation_and_timeout(self):
        job=self.launch('sleep 120')
        deadline=time.monotonic()+10
        while self.jobs.status(job)['status']!='running' and time.monotonic()<deadline:time.sleep(.1)
        self.assertEqual(self.jobs.status(job)['status'],'running')
        self.jobs.cancel(job)
        self.assertEqual(self.wait(job)['status'],'cancelled')
        active=subprocess.run(['/usr/bin/systemctl','is-active','--',unit(job)],capture_output=True)
        self.assertNotEqual(active.returncode,0)
        timeout=self.launch('sleep 120',timeout=1)
        self.assertEqual(self.wait(timeout)['status'],'timed_out')


if __name__=='__main__':unittest.main()
