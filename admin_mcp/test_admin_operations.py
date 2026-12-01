"""Portable operation validation, claims, routing and unknown-outcome tests."""
import sqlite3
import tempfile
from pathlib import Path
import time
import unittest
from contextlib import closing
from unittest import mock
import approval_intent
from admin_operation_approval import OperationManager, initialize
from admin_operation_spec import validate


class OperationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "approval.sqlite"
        self.policy = {"operators":["alice"], "allowed_actions":["admin_operation"]}
        def connect():
            db = sqlite3.connect(self.path)
            self.addCleanup(db.close)
            return db
        self.connect = connect
        with self.connect() as db:
            approval_intent.initialize(db)
            initialize(db)
            db.executescript("""CREATE TABLE credentials(id BLOB PRIMARY KEY, operator TEXT);
                CREATE TABLE recorded_approvals(request_id TEXT,operator TEXT,fingerprint TEXT,credential_id BLOB,approved_at INTEGER);""")
        self.worker = mock.Mock(side_effect=lambda method, **fields: {"plan_digest":"a"*64} if method == "plan" else {"status":"succeeded","execution_effect":"tests_executed"})
        self.manager = OperationManager(self.policy, "alice", self.connect, self.worker)

    def approve_fixture(self, request):
        # Ledger fixture only; hosted installed acceptance uses real WebAuthn.
        with self.connect() as db:
            db.execute("INSERT INTO credentials VALUES (?,?)", (b"fixture", "alice"))
            db.execute("INSERT INTO recorded_approvals VALUES (?,?,?,?,?)", (request["request_id"],"alice",request["fingerprint"],b"fixture",int(time.time())))

    def execute(self, request):
        return self.manager.execute(request["request_id"], request["fingerprint"])

    def test_request_binds_parameters_and_plan(self):
        request = self.manager.request("run_tests", {})
        with self.connect() as db:
            value, _ = approval_intent.load(db, request["request_id"], "alice")
        self.assertEqual(value["environment"], "recover-admin-operations")
        self.assertEqual(value["parameters"], {"operation":"run_tests","arguments":{},"plan_digest":"a"*64})
        self.assertIn("/admin/approve?request=", request["approval_url"])
        self.assertEqual(request["status"], "pending_passkey_approval")

    def test_unapproved_cannot_reach_executor(self):
        request = self.manager.request("run_tests", {})
        with self.assertRaises(PermissionError): self.execute(request)
        self.worker.assert_called_once()

    def test_approved_executes_once_and_has_durable_receipt(self):
        request = self.manager.request("run_tests", {})
        self.approve_fixture(request)
        execution=self.execute(request)
        self.assertEqual(execution["status"], "succeeded")
        self.assertEqual(execution["execution_effect"],"tests_executed")
        self.assertTrue(execution["effect_recorded"])
        self.assertEqual(execution,self.manager.status(request["request_id"]))
        reopened=OperationManager(self.policy,"alice",self.connect,self.worker)
        self.assertEqual(execution,reopened.status(request["request_id"]))
        with self.assertRaises(PermissionError): self.execute(request)
        self.assertEqual(self.manager.status(request["request_id"])["status"], "succeeded")
        self.assertEqual(self.worker.call_count, 2)

    def test_historical_receipt_reports_evidence_gap_without_inventing_no_effect(self):
        request=self.manager.request("run_tests",{})
        with self.connect() as db:
            db.execute("INSERT INTO operation_claims(request_id,operator,fingerprint,claimed_at,outcome) VALUES (?,?,?,?,?)",
                       (request["request_id"],"alice",request["fingerprint"],int(time.time()),"succeeded"))
        receipt=self.manager.status(request["request_id"])
        self.assertEqual(receipt["status"],"succeeded")
        self.assertEqual(receipt["execution_effect"],"unrecorded")
        self.assertFalse(receipt["effect_recorded"])
        self.assertIn("evidence_gap",receipt)

    def test_legacy_schema_migration_preserves_claim_history(self):
        path=Path(self.tmp.name)/"legacy.sqlite"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE operation_claims(request_id TEXT PRIMARY KEY,operator TEXT NOT NULL,fingerprint TEXT NOT NULL,claimed_at INTEGER NOT NULL,outcome TEXT NOT NULL)")
            db.execute("INSERT INTO operation_claims VALUES ('old','alice','fingerprint',1,'unknown')")
            db.commit();initialize(db);initialize(db)
            self.assertEqual(db.execute("SELECT request_id,outcome,result_json FROM operation_claims").fetchall(),[("old","unknown",None)])

    def test_crash_is_unknown_and_not_retried(self):
        request = self.manager.request("run_tests", {})
        self.approve_fixture(request)
        self.worker.side_effect = TimeoutError("worker disconnected")
        with self.assertRaises(TimeoutError): self.execute(request)
        self.assertEqual(self.manager.status(request["request_id"])["status"], "unknown")
        self.assertEqual(self.manager.status(request["request_id"])["execution_effect"], "unknown")
        with self.assertRaises(PermissionError): self.execute(request)

    def test_root_receipt_recovers_after_disconnect_without_reexecuting(self):
        request=self.manager.request('host_service',dict(service='recover-btc-v3-demo.service',action='restart'))
        self.approve_fixture(request)
        with mock.patch('operation_ipc.call',side_effect=TimeoutError('root reply disconnected')):
            with self.assertRaises(TimeoutError):self.execute(request)
        receipt=dict(status='succeeded',execution_effect='service_restart_attempted',host_receipt_recorded=True,
                     request_id=request['request_id'],postcondition_verified=True)
        with mock.patch('operation_ipc.call',return_value=receipt) as root:
            observed=self.manager.status(request['request_id'])
            self.assertEqual(observed['execution_effect'],'service_restart_attempted')
            self.assertTrue(observed['postcondition_verified'])
            self.assertEqual(root.call_args.args,('/run/recover-admin-host.sock',0,'status'))
            with self.assertRaises(PermissionError):self.execute(request)
            self.assertEqual(root.call_count,1)

    def test_wrong_fingerprint_and_policy_fail_closed(self):
        request = self.manager.request("run_tests", {})
        self.approve_fixture(request)
        with self.assertRaises(PermissionError): self.manager.execute(request["request_id"], "0"*64)
        self.policy["allowed_actions"] = []
        with self.assertRaises(PermissionError): self.execute(request)

    def test_expired_approval_cannot_execute(self):
        request = self.manager.request("run_tests", {})
        self.approve_fixture(request)
        with mock.patch.object(approval_intent.time, "time", return_value=int(time.time())+301):
            with self.assertRaises(ValueError): self.execute(request)

    def test_parameters_and_environment_not_interchangeable(self):
        request = self.manager.request("run_tests", {})
        with self.connect() as db:
            value, _ = approval_intent.load(db, request["request_id"], "alice")
        for override in ({"environment":"recover-admin-vm"}, {"mode":"dry-run"}, {"action":"deploy_version"}):
            with self.subTest(override=override), self.assertRaises(ValueError):
                approval_intent.check_target(dict(value, **override))

    def test_invalid_arguments(self):
        for operation, arguments in (("shell", {"command":"id"}), ("run_tests", {"command":"id"}),
            ("sync_source", {"commit_sha":"main"}), ("restart_service", {"service":"--help"}),
            ("database_backup", {"relative":"../orders.sqlite"}),
            ("disk_cleanup", {"profile":"package_cache_and_old_journal"}),
            ("git_commit", {"message":"hello\nworld"}), ("install_dependency", {"package":"--help","version":"1"})):
            with self.subTest(operation=operation), self.assertRaises(ValueError): validate(operation, arguments)

    def test_branch_and_test_profiles_are_scoped(self):
        self.assertEqual(validate('switch_source_branch',dict(branch='btc-v2-market-intelligence',commit_sha='a'*40))['commit_sha'],'a'*40)
        for branch in ('--help','../escape','refs/heads/../x','trailing/','a//b','name.lock'):
            with self.assertRaises(ValueError):validate('switch_source_branch',dict(branch=branch,commit_sha='a'*40))
        self.assertEqual(validate('run_test_profile',dict(profile='btc_v3')),dict(profile='btc_v3'))
        with self.assertRaises(ValueError):validate('run_test_profile',dict(profile='arbitrary-script'))


class RegistrationTests(unittest.TestCase):
    def test_mutations_route_to_approval_and_registration_is_not_global(self):
        import tb2_admin
        class Server:
            def __init__(self): self.tools = {}
            def tool(self):
                def register(function): self.tools[function.__name__] = function; return function
                return register
        manager = mock.Mock()
        server = Server()
        tb2_admin.register(server, operation_manager=manager)
        server.tools["run_tests"]()
        manager.request.assert_called_once_with("run_tests", {})
        self.assertTrue(server.tools["admin_capabilities"]()["administrative_execution_connected"])
        legacy = Server()
        tb2_admin.register(legacy)
        self.assertNotIn("execute_operation", legacy.tools)
        self.assertFalse(legacy.tools["admin_capabilities"]()["administrative_execution_connected"])


if __name__ == "__main__": unittest.main()
