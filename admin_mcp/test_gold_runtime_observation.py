"""Disposable proc/report fixtures; no real services, brokers or credentials."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
import fcntl
from unittest.mock import patch
from gold_control_backend import RuntimeObservation
from gold_runtime_gate import EntryGate
from gold_release_switch import release_name,PYTHON,BASE_ARGS

C='a'*40;M='b'*64
class RuntimeObservationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.now=int(time.time());self.uid=os.geteuid()
        self.proc=self.root/'proc';self.process=self.proc/'42';self.process.mkdir(parents=True)
        self.releases=self.root/'releases';self.target=self.releases/release_name(C);self.target.mkdir(parents=True)
        self.source=self.root/'journals';self.source.mkdir()
        self.locks=self.root/'locks';self.locks.mkdir(mode=0o700)
        self.lock=self.locks/'gold-123.lock';self.lock.touch(mode=0o600);info=self.lock.stat()
        self.lock_line=f'1: FLOCK ADVISORY WRITE 42 {os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino} 0 EOF\n'
        (self.proc/'locks').write_text(self.lock_line);(self.proc/'stat').write_text(f'btime {self.now-100}\n')
        (self.process/'stat').write_text('42 (fixture worker) '+' '.join(['S']+['0']*18+['100']))
        (self.process/'status').write_text('Uid:\t'+'\t'.join([str(self.uid)]*4)+'\n')
        (self.process/'cwd').symlink_to(self.target,target_is_directory=True)
        self.args=[PYTHON,*BASE_ARGS,'--entry-gate-commit',C,'--entry-gate-manifest',M]
        (self.process/'cmdline').write_bytes(b'\0'.join(x.encode() for x in self.args)+b'\0')
        (self.process/'environ').write_bytes(b'PYTHONDONTWRITEBYTECODE=1\0')
        gate_root=self.root/'gate';gate_root.mkdir(mode=0o700);(gate_root/'entry.lock').touch(mode=0o600)
        (gate_root/'entry.json').write_text(json.dumps(dict(version=1,symbol='XAUTUSD',environment='demo',commit_sha=C,manifest_sha256=M,generation=0,paused=True)))
        self.gate=EntryGate(C,M,root=gate_root,trust_root=lambda p:p,owner=self.uid)
        self.state=dict(ActiveState='active',SubState='running',MainPID='42',ControlPID='0',NeedDaemonReload='no',
            WorkingDirectory=str(self.target),ExecStart='{ argv[]='+' '.join(self.args)+' ; }')
        self.report=dict(symbol='XAUTUSD',mode='demo_mark_execution',execution_enabled=True,timestamp=self.now,
                         controller={'status':'entry_scanning_paused'},errors={})
        self.write_report()
        self.observer=RuntimeObservation(self.gate,account='123',owner=self.uid,source=self.source,
            releases=self.releases,locks=self.locks,proc=self.proc,call=lambda *a:'\n'.join(k+'='+v for k,v in self.state.items()),clock=lambda:self.now)
    def write_report(self):
        self.path=self.source/'mark_execution_status.json';self.path.write_text(json.dumps(self.report));self.path.chmod(0o600)
    def test_identity_and_lock_are_not_signature_or_reconciliation(self):
        out=self.observer.inspect()
        self.assertTrue(out['runtime_identity_verified']);self.assertEqual(out['process_start_ticks'],100)
        self.assertFalse(out['signature_verified']);self.assertFalse(out['reconciliation_verified'])
        self.assertEqual(out['execution_effect'],'none')
    def test_kernel_owner_lock_is_required(self):
        (self.proc/'locks').write_text('')
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_kernel_lock_wrong_process_is_rejected(self):
        (self.proc/'locks').write_text(self.lock_line.replace('WRITE 42','WRITE 43'))
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_wrong_runtime_arguments_are_rejected(self):
        (self.process/'cmdline').write_bytes(b'python3\0other.py\0')
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_missing_bytecode_policy_is_rejected(self):
        (self.process/'environ').write_bytes(b'OTHER_SETTING=value\0')
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_new_pid_cannot_reuse_old_report_with_fresh_json_clock(self):
        os.utime(self.path,ns=(1,1))
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_stale_or_failed_runtime_is_rejected(self):
        for patch_doc in ({'timestamp':self.now-31},{'errors':{'cycle':'ValueError'}},{'execution_enabled':1}):
            with self.subTest(patch_doc=patch_doc):
                original=dict(self.report);self.report.update(patch_doc);self.write_report()
                with self.assertRaises(PermissionError):self.observer.inspect()
                self.report=original
    def test_pid_reuse_during_observation_is_rejected(self):
        with patch.object(self.observer,'start_ticks',side_effect=[100,101]):
            with self.assertRaises(PermissionError):self.observer.inspect()
    def test_gate_generation_change_is_rejected(self):
        first=self.gate.observe();second=dict(first,generation=1)
        with patch.object(self.gate,'observe',side_effect=[first,second]):
            with self.assertRaises(PermissionError):self.observer.inspect()
    def test_wrong_service_state_is_rejected(self):
        self.state['ControlPID']='7'
        with self.assertRaises(PermissionError):self.observer.inspect()
    def test_locked_observation_requires_real_exclusive_kernel_lock(self):
        with self.assertRaises(PermissionError):self.observer.inspect_locked()
        with self.gate._locked(fcntl.LOCK_SH):
            with self.assertRaises(PermissionError):self.observer.inspect_locked()
        with self.gate._locked(fcntl.LOCK_EX):
            self.assertTrue(self.observer.inspect_locked()['runtime_identity_verified'])
    def test_calendar_reuses_policy_without_creating_release_cache(self):
        module=self.target/'recover_trading';module.mkdir()
        path=module/'gold_v2_entry_hours.py';path.write_text('def entry_pause_reason(timestamp):\n    return None\n')
        self.assertTrue(self.observer.operating_window())
        self.assertEqual([p.name for p in module.iterdir()],['gold_v2_entry_hours.py'])
        path.write_text("def entry_pause_reason(timestamp):\n    return 'calendar_update_required'\n")
        self.assertFalse(self.observer.operating_window())

if __name__=='__main__':unittest.main()
