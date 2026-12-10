import unittest
import struct
from unittest.mock import MagicMock,patch
import gold_control_client as client
from gold_control_client import Control,CHECKS,MUTATIONS,EFFECTS,binding
from host_operation_spec import validate

C="a"*40;M="b"*64;S="c"*64;R="d"*64;F="e"*64;NOW=100

def observation(action,**changes):
    o=dict(binding(action,C,M),observed_at=NOW,state_digest=S,
           checks={k:True for k in CHECKS[action]},operation_authorized=False,execution_effect="none")
    o.update(changes);return o

class Tests(unittest.TestCase):
    def test_all_mutation_bindings(self):
        for action in MUTATIONS:
            with self.subTest(action=action):
                self.assertEqual(validate(action,dict(commit_sha=C,manifest_sha256=M,state_digest=S))["state_digest"],S)
                with self.assertRaises(ValueError):validate(action,dict(commit_sha=C,manifest_sha256=M,state_digest=S,service="other"))
    def test_absent_backend(self):
        def missing(*a,**k):raise FileNotFoundError()
        r=Control(call=missing,clock=lambda:NOW).observe("gold_reconcile",C,M)
        self.assertEqual(r["status"],"backend_unavailable_or_unverified");self.assertFalse(r["operation_authorized"])
    def test_valid_observation_is_not_authorization(self):
        r=Control(call=lambda m,**k:observation(k["action"]),clock=lambda:NOW).observe("gold_postdeploy_verify",C,M)
        self.assertEqual(r["status"],"observed");self.assertFalse(r["operation_authorized"])
    def test_stale_state(self):
        c=Control(call=lambda m,**k:observation(k["action"],observed_at=NOW-31),clock=lambda:NOW)
        with self.assertRaises(ValueError):c.plan("gold_resume",C,M,S)
    def test_wrong_scope(self):
        c=Control(call=lambda m,**k:observation(k["action"],environment="live"),clock=lambda:NOW)
        with self.assertRaises(ValueError):c.plan("gold_release_deploy",C,M,S)
    def test_changed_state(self):
        c=Control(call=lambda m,**k:observation(k["action"],state_digest="f"*64),clock=lambda:NOW)
        with self.assertRaises(PermissionError):c.plan("gold_resume",C,M,S)
    def test_failed_prerequisite(self):
        checks={k:True for k in CHECKS["gold_entry_pause"]};checks["protective_management"]=False
        c=Control(call=lambda m,**k:observation(k["action"],checks=checks),clock=lambda:NOW)
        with self.assertRaises(PermissionError):c.plan("gold_entry_pause",C,M,S)
    def test_fake_authority(self):
        c=Control(call=lambda m,**k:observation(k["action"],operation_authorized=True),clock=lambda:NOW)
        with self.assertRaises(ValueError):c.plan("gold_checkpoint",C,M,S)
    def test_receipt_binding_and_no_retry(self):
        for action in MUTATIONS:
            calls=[]
            def fake(method,**k):
                calls.append(method)
                if method=="plan":return observation(k["action"])
                artifact={'checkpoint_manifest_sha256':'d'*64} if action=='gold_checkpoint' else {}
                return dict(k,status="succeeded",execution_effect=EFFECTS[action],postcondition_verified=True,**artifact)
            r=Control(call=fake,clock=lambda:NOW).execute(action,C,M,S,request_id=R,fingerprint=F)
            self.assertTrue(r["postcondition_verified"]);self.assertEqual(calls,["plan","execute"])
    def test_bad_receipt(self):
        calls=[]
        def fake(method,**k):
            calls.append(method)
            if method=="plan":return observation(k["action"])
            return dict(k,status="succeeded",execution_effect="entry_resume_verified",postcondition_verified=False)
        with self.assertRaises(RuntimeError):Control(call=fake,clock=lambda:NOW).execute("gold_resume",C,M,S,request_id=R,fingerprint=F)
        self.assertEqual(calls,["plan","execute"])

    def test_readonly_transport_timeout_is_scoped(self):
        for method,action,expected in (
            ("observe","gold_reconcile",60),
            ("observe","gold_postdeploy_verify",60),
            ("observe","gold_resume",60),
            ("plan","gold_resume",60),
            ("execute","gold_resume",120),
            ("execute","gold_checkpoint",360),
            ("execute","gold_release_deploy",360),
            ("execute","gold_release_rollback",360),
            ("plan","gold_checkpoint",60),
            ("observe","gold_checkpoint",60),
        ):
            with self.subTest(method=method,action=action):
                sock=MagicMock()
                sock.__enter__.return_value=sock
                sock.getsockopt.return_value=struct.pack("3i",1,0,0)
                sock.recv.return_value=b'{"fixture":true}\n'
                with patch.object(client,"protected_socket"),patch.object(client.socket,"socket",return_value=sock):
                    self.assertEqual(client.transport(method,**binding(action,C,M)),{"fixture":True})
                sock.settimeout.assert_called_once_with(expected)
