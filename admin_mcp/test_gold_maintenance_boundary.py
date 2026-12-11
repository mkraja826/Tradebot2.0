"""Disposable integration of existing lock, checkpoint and release selector."""
import os,fcntl,time,tempfile,sqlite3,unittest,hashlib
from pathlib import Path
from contextlib import closing
from gold_maintenance_boundary import maintenance
from gold_maintenance_checkpoint import checkpoint,JOURNALS
from gold_release_switch import select,render,release_name,BASELINE,SELECTOR,PYTHON,BASE_ARGS
from gold_release_registry import sha
C="a"*40;M="b"*64;R="c"*64
class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name);self.src=self.root/"journals";self.locks=self.root/"locks"
        self.dest=self.root/"checkpoints";self.unit=self.root/"unit";self.releases=self.root/"releases"
        for d in (self.src,self.locks,self.dest,self.unit,self.releases):d.mkdir(mode=0o700)
        self.lock=self.locks/"gold-123.lock";self.lock.touch(mode=0o600)
        for n in JOURNALS:
            with closing(sqlite3.connect(self.src/n)) as db:
                db.execute("CREATE TABLE events(id INTEGER)")
                db.execute("INSERT INTO events VALUES(1)")
                if n!="entry_qa.sqlite":
                    db.execute("CREATE TABLE gold_v2_runtime_owner(singleton INTEGER,account_id TEXT)")
                    db.execute("INSERT INTO gold_v2_runtime_owner VALUES(1,'123')")
                db.commit()
            (self.src/n).chmod(0o600)
        for n in (BASELINE,release_name(C)):(self.releases/n).mkdir()
        self.selector=self.unit/SELECTOR;self.selector.write_bytes(render(self.releases,BASELINE))
        self.current=BASELINE;self.active=False;self.writer=False
        self.raw=dict(symbol="XAUTUSD",environment="demo",journal_read_only=True,broker_requests="GET only",
                      account_identity_sha256=hashlib.sha256(b'123').hexdigest(),
                      operation_authorized=False,execution_effect="none",demo_identity_verified=True,
                      broker_snapshot_unchanged=True,active_orders_complete=True,position_state="flat",bracket_state="no_orders_observed",
                      unresolved_order_count=0,pending_management_count=0,outstanding_episodes=1,
                      outstanding_episodes_after_read=1,complete_fill_history=True,recovery_replay_status="closed")
    def probe(self):return dict(self.raw,observed_at=int(time.time()))
    def call(self,*args):
        if args[0]=="daemon-reload":
            self.current=release_name(C) if b"--entry-gate-commit" in self.selector.read_bytes() else BASELINE
            return ""
        argv=(PYTHON,*BASE_ARGS) if self.current==BASELINE else (PYTHON,*BASE_ARGS,"--entry-gate-commit",C,"--entry-gate-manifest",M)
        return "\n".join(["ActiveState="+("active" if self.active else "inactive"),"SubState="+("running" if self.active else "dead"),
                          "MainPID="+("123" if self.active else "0"),"ControlPID=0","NeedDaemonReload=no",
                          "WorkingDirectory="+str(self.releases/self.current),"ExecStart={ argv[]="+" ".join(argv)+" ; }"])
    def boundary(self):
        return maintenance(account="123",owner=os.geteuid(),probe=self.probe,source=self.src,locks=self.locks,
                           call=self.call,scan=lambda _:self.writer)
    def backup(self):
        return checkpoint(request_id=R,commit_sha=C,manifest_sha256=M,maintenance=self.boundary,
                          account="123",owner=os.geteuid(),source=self.src,destination=self.dest,
                          trust_destination=lambda p:p,seconds=10)
    def switch(self):
        return select(commit=C,manifest=M,expected_selector_sha256=sha(self.selector.read_bytes()),direction="deploy",
                      maintenance=self.boundary,verify_release=lambda *a:True,root=self.releases,unit_dir=self.unit,
                      call=self.call,trust=lambda p:p,directory=lambda p:p)
    def test_checkpoint_and_selector_with_real_lock(self):
        self.assertTrue(self.backup()["integrity_verified"])
        self.assertTrue(self.switch()["selector_verified"])
    def test_live_service_denied(self):
        self.active=True
        with self.assertRaises(PermissionError):self.backup()
    def test_existing_owner_denied(self):
        with self.lock.open("rb") as fd:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):self.backup()
    def test_write_handle_denied(self):
        self.writer=True
        with self.assertRaises(PermissionError):self.backup()
    def test_open_position_denied(self):
        self.raw["position_state"]="open"
        with self.assertRaises(PermissionError):self.switch()
    def test_inflight_order_denied(self):
        self.raw["unresolved_order_count"]=1
        with self.assertRaises(PermissionError):self.backup()
    def test_lock_replacement_detected(self):
        with self.boundary() as check:
            self.lock.unlink();self.lock.touch(mode=0o600)
            with self.assertRaises(PermissionError):check()
    def test_verified_evidence_cleared_on_failed_recheck(self):
        with self.boundary() as check:
            self.assertEqual(check.evidence['position_state'],'flat')
            self.assertTrue(check.local_check())
            self.writer=True
            self.assertFalse(check())
            self.assertIsNone(check.evidence)
    def test_reconciled_empty_runtime_keeps_maintenance_available(self):
        self.raw.update(outstanding_episodes=0,outstanding_episodes_after_read=0,
                        recovery_replay_status='no_outstanding_episodes')
        with self.boundary() as check:self.assertTrue(check())
        self.raw['complete_fill_history']=False
        with self.assertRaises(PermissionError):
            with self.boundary():pass
    def test_empty_count_does_not_replace_terminal_evidence(self):
        self.raw.update(outstanding_episodes=0,outstanding_episodes_after_read=0)
        with self.assertRaises(PermissionError):
            with self.boundary():pass
    def test_other_demo_account_is_not_gold_ownership(self):
        self.raw['account_identity_sha256']=hashlib.sha256(b'456').hexdigest()
        with self.assertRaises(PermissionError):
            with self.boundary():pass
    def test_proof_reuse_is_scoped_fresh_and_final_can_force_new_get(self):
        clock=[int(time.time())];calls=[0]
        def probe():
            calls[0]+=1
            return dict(self.raw,observed_at=clock[0])
        def context():
            return maintenance(account='123',owner=os.geteuid(),probe=probe,source=self.src,locks=self.locks,
                call=self.call,scan=lambda _:self.writer,clock=lambda:clock[0])
        with context() as check:
            self.assertTrue(check());self.assertEqual(calls[0],1)
            clock[0]+=31;self.assertTrue(check());self.assertEqual(calls[0],2)
            self.assertTrue(check.fresh());self.assertEqual(calls[0],3)
        with context() as check:
            self.assertEqual(calls[0],4)
