"""Approval continuity fixture coverage; no live gateway or signer mutations."""
import contextlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from approval_rollback_authorization import DOMAIN
from approval_audit_chain import canonical
import consolidated_approval_continuity as continuity
import consolidated_migration_fence as fence
import consolidated_host_installer as installer
import rollback_migration_console as console

class ContinuityTests(unittest.TestCase):
    def test_gateway_is_not_stopped_with_execution_admission(self):
        self.assertNotIn(continuity.GATEWAY,fence.UNITS)
        with patch.object(installer,"systemctl") as systemctl,patch.object(installer,"require_quiet"):
            installer.stop_admission()
            installer.start_admission()
        for call in systemctl.call_args_list:
            self.assertNotIn(continuity.GATEWAY,call.args)
        self.assertEqual(systemctl.call_args_list[0].args,("stop",installer.TUNNEL,*installer.SOCKETS))

    def test_gateway_override_is_pinned_and_only_existing_service_group(self):
        commit="a"*40
        value=continuity.gateway_override(commit).decode()
        self.assertIn("/rollback-signer-candidates/"+commit+"/bootstrap/approval_gateway.py",value)
        self.assertIn("SupplementaryGroups=recover-rollback-ipc",value)
        self.assertNotIn("/opt/recover-admin-v2/bootstrap/",value)
        with self.assertRaises(ValueError):continuity.gateway_override("../bootstrap")

    def test_console_requests_exact_reverse_scope_and_verifies_signature(self):
        key=Ed25519PrivateKey.generate()
        other=Ed25519PrivateKey.generate()
        reviewed={"target":"a"*40,"source":"b"*40}
        rid,fp="c"*64,"d"*64
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            with patch.object(console,"approval_identity",lambda:contextlib.nullcontext(123)),patch.object(console,"protected_call",return_value={"request_id":rid,"fingerprint":fp}) as call:
                result=console.request(p,reviewed,"fixture")
            self.assertEqual(result["status"],"awaiting_independent_passkey")
            self.assertEqual(call.call_args.args[2]["source"],reviewed["target"])
            self.assertEqual(call.call_args.args[2]["target"],reviewed["source"])
            auth={"root":str(console.release.ROOT),"from":reviewed["target"],"to":reviewed["source"],"nonce":rid,"expires":int(time.time())+180}
            signature=key.sign(DOMAIN+canonical(auth))
            class Pin:
                def __init__(self,data):self.data=data
                def read_bytes(self):return self.data
            def trusted(path):
                if path.name=="rollback.pub":return Pin(key.public_key().public_bytes_raw())
                if path.name=="release.pub":return Pin(other.public_key().public_bytes_raw())
                return path
            with patch.object(console,"approval_identity",lambda:contextlib.nullcontext(123)),patch.object(console.release,"trusted",trusted),patch.object(console,"submit",return_value=(auth,signature)) as issue:
                output=console.issue(p,reviewed,"fixture")
                self.assertTrue(issue.call_args.kwargs["protected"])
            path=Path(output["authorization_file"])
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertEqual(json.loads(path.read_bytes())["authorization"],auth)
            self.assertNotIn("signature",output)

    def test_console_does_not_create_token_when_signer_denies(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            installer.atomic_json(p/"rollback-request.json",{"request_id":"c"*64,"fingerprint":"d"*64})
            class Pin:
                def __init__(self,path):self.path=path
                def read_bytes(self):return b"a"*32 if self.path.name=="rollback.pub" else b"b"*32
            with patch.object(console.release,"trusted",side_effect=lambda p:Pin(p) if p.suffix==".pub" else p),patch.object(console,"approval_identity",lambda:contextlib.nullcontext(123)),patch.object(console,"submit",side_effect=PermissionError("missing passkey")):
                with self.assertRaises(PermissionError):console.issue(p,{"target":"a"*40,"source":"b"*40},"fixture")
            self.assertEqual([x.name for x in p.iterdir()],["rollback-request.json"])
