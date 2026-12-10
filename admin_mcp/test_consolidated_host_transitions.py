"""Exercise actual installer transitions in disposable host fixtures.

Real renames, fsyncs, journal, fence, claim ledger and rollback signatures.
Systemd, production trust paths and release selection verification are replaced
by fixture adapters. This is NOT a live host commissioning test.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from contextlib import ExitStack,contextmanager,nullcontext
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import consolidated_host_installer as h
import consolidated_migration_fence as fence
import approval_execution,approval_intent,approval_webauthn
from passkey_store import CredentialStore
from approval_rollback_authorization import DOMAIN,consume
from approval_audit_chain import canonical

class Interrupted(Exception):pass

class HostTransitionTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.base=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.live=self.base/"bootstrap"
        self.live.mkdir()
        (self.live/"code.py").write_bytes(b"old")
        self.source="a"*40
        self.target="b"*40
        self.root=self.base/"control"
        self.root.mkdir()
        (self.root/"current").write_text(self.source+"\n")
        self.state=self.base/"state"
        self.state.mkdir(mode=0o700)
        self.backups=self.base/"backups"
        self.backups.mkdir()
        self.candidates=self.base/"candidates"
        (self.candidates/self.target).mkdir(parents=True)
        (self.candidates/self.target/"bootstrap.tar.gz").write_bytes(b"fixture")
        self.keys=self.base/"keys"
        self.keys.mkdir()
        self.signer=Ed25519PrivateKey.generate()
        (self.keys/"rollback.pub").write_bytes(self.signer.public_key().public_bytes_raw())
        (self.keys/"release.pub").write_bytes(Ed25519PrivateKey.generate().public_key().public_bytes_raw())
        self.snap={"files":{"bootstrap/code.py":hashlib.sha256(b"old").hexdigest()}}
        self.review={"source":self.source,"target":self.target,"sequence":2,
                     "manifest_sha256":"c"*64,"recovery_sha256":"d"*64}
        self.plan=h.digest(self.review)
        backup=self.backups/(self.source+"-"+"d"*16)
        backup.mkdir()
        (backup/"RECOVERY-INVENTORY.json").write_text(json.dumps(self.snap))
        self.db=sqlite3.connect(":memory:")
        self.stack.callback(self.db.close)
        CredentialStore(self.db)
        approval_intent.initialize(self.db)
        approval_execution.initialize(self.db)
        approval_webauthn.initialize(self.db)
        self.policy={"operators":["fixture"],"allowed_actions":["upgrade_admin"]}
        self.rid,self.fp=approval_intent.create(self.db,self.policy,"fixture","upgrade_admin",
            {"root":approval_intent.VM_ROOT,"from_commit":self.source,"commit_sha":self.target})
        # A fixture approval row only; actual WebAuthn cryptography is tested
        # separately by test_connector_authorization.
        self.db.execute("INSERT INTO credentials VALUES (?,?,?,?)",(b"fixture","fixture",b"public",0))
        self.db.execute("INSERT INTO recorded_approvals VALUES (?,?,?,?,?)",(self.rid,"fixture",self.fp,b"fixture",int(time.time())))
        self.db.commit()
        self.tx=self.state/self.rid
        self.tx.mkdir(mode=0o700)
        h.atomic_json(self.tx/"plan.json",self.review)
        h.atomic_json(self.tx/"journal.json",{"phase":"requested","request_id":self.rid,"fingerprint":self.fp,"plan_sha256":self.plan})
        self.marker=self.base/"fence"
        self.token=self.base/"token.json"
        self.auth={"root":str(self.root),"from":self.target,"to":self.source,
                   "nonce":"e"*64,"expires":int(time.time())+240}
        self.token.write_text(json.dumps({"authorization":self.auth,"signature":self.signer.sign(DOMAIN+canonical(self.auth)).hex()}))
        self.admission=True
        self.fail_phase=None
        self.real_phase=h.phase
        def P(obj,name,value):self.stack.enter_context(patch.object(obj,name,value))
        P(h,"BASE",self.base);P(h,"BOOTSTRAP",self.live);P(h,"STATE",self.state);P(h,"RECOVERY",self.backups)
        P(h.release,"ROOT",self.root);P(h.release,"KEYS",self.keys);P(h.release,"CONSOLIDATED_CANDIDATES",self.candidates)
        P(h.release,"trusted",lambda p:p)
        P(h.staging,"_protected_directory",lambda p:p if p.is_dir() and not p.is_symlink() else self.denied())
        P(h,"plan",lambda *args:self.review)
        P(h,"existing_activation_lock",nullcontext)
        P(h,"config",lambda:({"operator":"fixture"},self.policy))
        P(h,"approval_ledger",lambda cfg:nullcontext(self.db))
        P(h,"confirm_source",lambda *args:None)
        P(h,"prepare_bootstrap",self.prepare)
        P(h,"current_code_matches",self.match)
        P(h,"stop_admission",self.stop)
        P(h,"start_admission",self.start)
        P(h,"require_active_admission",lambda:self.assertTrue(self.admission))
        P(h,"rollback_token",self.verify_token)
        P(h,"phase",self.phase)
        P(h.release,"verify",lambda commit:("fixture",1))
        P(h.release,"verify_selected_backend",self.verify_selected_fixture)
        P(h.package,"verify_signature",lambda *args:{"manifest_sha256":self.review["manifest_sha256"]})
        P(h.package,"verified_bootstrap_payload",lambda *args,**kwargs:{"code.py":b"new"})
        P(h.consolidated_recovery,"verify_snapshot",lambda *args:None)
        P(fence,"arm",lambda rid,digest: self.arm(rid,digest))
        P(fence,"clear",lambda rid,digest,verify: self.clear(rid,digest,verify))
        P(fence,"require_commissioned",lambda *args:True)
        P(h.continuity,"require_ready",lambda *args:True)
        import vm_control
        P(vm_control,"serving_revision",lambda:h.release.active())
        # The real ledger claim recognizes only its fixed production root.
        # Adapt that constant in this isolated process, never on the host.
        P(approval_intent,"VM_ROOT",str(self.root))
        # Recreate the fixture intent under the now-isolated root binding.
        self.db.execute("DELETE FROM recorded_approvals")
        self.db.execute("DELETE FROM admin_intents")
        self.db.commit()
        shutil.rmtree(self.tx)
        self.rid,self.fp=approval_intent.create(self.db,self.policy,"fixture","upgrade_admin",
            {"root":str(self.root),"from_commit":self.source,"commit_sha":self.target})
        self.db.execute("INSERT INTO recorded_approvals VALUES (?,?,?,?,?)",(self.rid,"fixture",self.fp,b"fixture",int(time.time())))
        self.db.commit()
        self.tx=self.state/self.rid;self.tx.mkdir(mode=0o700)
        h.atomic_json(self.tx/"plan.json",self.review)
        h.atomic_json(self.tx/"journal.json",{"phase":"requested","request_id":self.rid,"fingerprint":self.fp,"plan_sha256":self.plan})

    def verify_selected_fixture(self,commit):
        if commit not in (self.source,self.target):raise PermissionError("unknown fixture revision")
        self.assertEqual(h.release.active(),commit)
        expected=b"old" if commit==self.source else b"new"
        self.match({"files":{"bootstrap/code.py":hashlib.sha256(expected).hexdigest()}},self.live)
    def denied(self):raise PermissionError("invalid fixture directory")
    def prepare(self,p,reviewed):
        (p/"next-bootstrap").mkdir()
        (p/"next-bootstrap"/"code.py").write_bytes(b"new")
    def match(self,snapshot,path=None):
        path=self.live if path is None else path
        for name,d in snapshot["files"].items():
            if hashlib.sha256((path/Path(name).name).read_bytes()).hexdigest()!=d:
                raise PermissionError("fixture tree mismatch")
    def verify_token(self,path,reviewed,**kwargs):
        value=json.loads(path.read_text())
        auth=value["authorization"];sig=bytes.fromhex(value["signature"])
        self.signer.public_key().verify(sig,DOMAIN+canonical(auth))
        self.assertEqual((auth["root"],auth["from"],auth["to"]),(str(self.root),self.target,self.source))
        if auth["expires"]-int(time.time())<kwargs.get("minimum_seconds",1):raise PermissionError("expired fixture")
        return auth,sig,self.signer.public_key().public_bytes_raw()
    def arm(self,rid,digest):
        from consolidated_migration_fence import binding
        value=binding(rid,digest)
        if self.marker.exists():
            self.assertEqual(json.loads(self.marker.read_text()),value)
        else:h.atomic_json(self.marker,value)
    def clear(self,rid,digest,verify):
        self.assertTrue(self.marker.exists())
        self.assertTrue(verify())
        self.marker.unlink()
    def stop(self):
        self.assertTrue(self.marker.exists())
        self.admission=False
    def start(self):
        self.assertFalse(self.marker.exists())
        self.admission=True
    def phase(self,p,journal,value):
        if self.fail_phase==value:
            self.fail_phase=None
            raise Interrupted(value)
        return self.real_phase(p,journal,value)
    def install(self):return h.install(self.rid,self.fp,self.plan,self.token)
    def recover(self):return h.recover(self.rid,self.plan,self.token)
    def test_success(self):
        self.assertEqual(self.install()["status"],"succeeded")
        self.assertEqual(h.release.active(),self.target)
        self.assertTrue(self.admission)
        self.assertEqual((self.tx/"prior-bootstrap"/"code.py").read_bytes(),b"old")
    def test_interruption_after_prior_rename(self):
        self.fail_phase="prior_retained"
        with self.assertRaises(Interrupted):self.install()
        self.assertFalse(self.admission)
        self.assertTrue(self.marker.exists())
        self.assertEqual(self.recover()["status"],"source_restored")
        self.assertEqual((self.live/"code.py").read_bytes(),b"old")
        self.assertTrue(self.admission)
    def test_interruption_after_target_selection(self):
        self.fail_phase="target_selected"
        with self.assertRaises(Interrupted):self.install()
        self.assertEqual(h.release.active(),self.target)
        self.assertFalse(self.admission)
        self.assertEqual(self.recover()["status"],"source_restored")
        self.assertEqual(h.release.active(),self.source)
        self.assertTrue((self.root/(".used-"+self.auth["nonce"])).exists())
        self.assertEqual((self.tx/"failed-bootstrap"/"code.py").read_bytes(),b"new")
        self.assertTrue(self.admission)
    def test_missing_rollback_token_leaves_target_fenced(self):
        self.fail_phase="target_selected"
        with self.assertRaises(Interrupted):self.install()
        with self.assertRaises(PermissionError):h.recover(self.rid,self.plan)
        self.assertTrue(self.marker.exists())
        self.assertFalse(self.admission)
