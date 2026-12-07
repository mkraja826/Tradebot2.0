"""Isolated NexusTrade staging launcher regression checks (no broker IO)."""
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import unittest

from tradebot.dashboard import create_handler
from tradebot.nexus_staging import build_state, parse_args, main


@contextmanager
def mock_http_server(state=None, react_dir=None):
    # Always returns unavailable financial metrics; no real credentials.
    state = build_state() if state is None else state
    srv = ThreadingHTTPServer(
        ("127.0.0.1", 0), create_handler(state, read_only=True, react_dir=react_dir))
    worker = Thread(target=srv.serve_forever, daemon=True)
    worker.start()
    try:
        yield "http://127.0.0.1:" + str(srv.server_port)
    finally:
        srv.shutdown()
        srv.server_close()
        worker.join(timeout=5)


class StagingLauncherTests(unittest.TestCase):
    def test_react_csp_allows_only_the_demo_public_stream(self):
        with TemporaryDirectory() as directory:
            Path(directory, 'index.html').write_text('<html></html>')
            Path(directory, 'assets').mkdir()
            Path(directory, 'assets', 'app.js').write_text('void 0')
            with mock_http_server(react_dir=directory) as host:
                with urlopen(host) as response:
                    csp = response.headers['Content-Security-Policy']
                self.assertIn("connect-src 'self' wss://socket-ind-pub.testnet.deltaex.org;", csp)
                self.assertNotIn('wss://socket.india.delta.exchange', csp)
                self.assertIn("script-src 'self';", csp)
            with mock_http_server() as host:
                with urlopen(host) as response:
                    self.assertIn("connect-src 'self';", response.headers['Content-Security-Policy'])

    def test_storage_action_needs_owner_origin_nonce_and_leaves_trade_posts_disabled(self):
        from tradebot.dashboard_storage import StorageMaintenance
        import os
        with TemporaryDirectory() as directory:
            Path(directory,'requests').mkdir()
            state=build_state()
            state.storage_maintenance=StorageMaintenance(directory,'owner@example.test')
            with mock_http_server(state) as host:
                with urlopen(host+'/api/storage-cleanup') as r:token=json.load(r)['csrf']
                headers={'Content-Type':'application/json','Origin':'https://tradingbot.micirql.com',
                         'Cf-Access-Authenticated-User-Email':'owner@example.test','X-Nexus-Storage-CSRF':token}
                for changes in ({'Origin':'https://evil.test'},{'X-Nexus-Storage-CSRF':''},{'Cf-Access-Authenticated-User-Email':'other@example.test'}):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(host+'/api/storage-cleanup/scan',data=b'{}',headers={**headers,**changes}))
                    self.assertEqual(error.exception.code,403)
                with patch.object(os,'O_NOFOLLOW',getattr(os,'O_NOFOLLOW',0),create=True):
                    with urlopen(Request(host+'/api/storage-cleanup/scan',data=b'{}',headers=headers)) as r:
                        self.assertEqual(r.status,202)
                self.assertEqual(len(list(Path(directory,'requests').glob('*.json'))),1)
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(host+'/api/fire',data=b'{}',headers=headers))
                self.assertEqual(error.exception.code,405)

    def test_health_export_route_is_readonly_and_sanitized(self):
        import time
        with TemporaryDirectory() as directory:
            Path(directory, "health.json").write_text(json.dumps({
                "generated": time.time(), "execution_effect": "none",
                "source": "sanitized_vm_health", "services": [], "credential": "never-display"}))
            with mock_http_server(build_state(export_dir=directory)) as host:
                with urlopen(host + "/api/system-health", timeout=5) as r:
                    report = json.load(r)
                self.assertTrue(report["available"])
                self.assertNotIn("never-display", json.dumps(report))
                with self.assertRaises(HTTPError) as error:
                    urlopen(Request(host + "/api/system-health", data=b"", method="POST"), timeout=5)
                self.assertEqual(error.exception.code, 405)

    def test_options_route_is_export_only_and_cannot_mutate(self):
        import time
        with TemporaryDirectory() as directory:
            with mock_http_server(build_state(export_dir=directory)) as host:
                with urlopen(host + "/api/options-qa", timeout=5) as r:
                    self.assertFalse(json.load(r)["available"])
                now = time.time()
                Path(directory, "options-qa.json").write_text(json.dumps({
                    "mode": "sanitized_read_only_options_QA", "account_suffix": "4574",
                    "observed_at": now, "monitor_observed_at": now,
                    "monitor_fresh": True, "diagnostic_ready": True,
                    "execution_enabled": False, "autonomous_ready": False,
                    "trading_controls_available": False, "secret": "never-display"
                }))
                with urlopen(host + "/api/options-qa", timeout=5) as r:
                    report = json.load(r)
                    self.assertEqual(r.headers.get("Cache-Control"), "no-store")
                self.assertTrue(report["available"])
                self.assertFalse(report["execution_enabled"])
                self.assertNotIn("never-display", json.dumps(report))
                for path in ("/api/options-qa", "/api/options/order", "/api/options/close"):
                    with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                        urlopen(Request(host + path, data=b"{}", method="POST"), timeout=5)
                    self.assertEqual(error.exception.code, 405)
        with mock_http_server() as host:
            with self.assertRaises(HTTPError) as error:
                urlopen(host + "/api/options-qa", timeout=5)
            self.assertEqual(error.exception.code, 404)

    def test_production_port_requires_exports_and_compiled_frontend(self):
        args = parse_args(["--production", "--port", "18766", "--export-dir", "/safe/exports",
                           "--react-dir", "/safe/react", "--allowed-host", "tradingbot.micirql.com"])
        self.assertEqual(args.allowed_host, ["tradingbot.micirql.com"])
        for extra in (["--production"], ["--production", "--export-dir", "/safe/exports"],
                      ["--allowed-host", "*"], ["--allowed-host", "example.com:443"],
                      ["--production", "--port", "18768", "--export-dir", "/safe/exports", "--react-dir", "/safe/react"]):
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                parse_args(extra)

    def test_default_state_fails_closed_with_no_signed_financial_evidence(self):
        with patch.dict("os.environ", {}, clear=True):
            state = build_state()
        overview = state.isolated_accounts.snapshot()
        report = state.isolated_accounts.performance.snapshot()
        self.assertEqual(set(overview["accounts"]), {"BTC", "GOLD"})
        self.assertEqual(set(report["accounts"]), {"BTC", "GOLD"})
        self.assertTrue(report["is_mock"])
        self.assertTrue(report["stale"])
        self.assertFalse(state.snapshot()["trade_authorized"])
        for label in ("BTC", "GOLD"):
            account = report["accounts"][label]
            self.assertEqual(account["status"], "unavailable")
            self.assertIsNone(account["official_since_inception_wallet"])
            self.assertFalse(account["is_account_net_realized_pnl"])

    def test_mock_server_rejects_legacy_actions_and_gets(self):
        with mock_http_server() as host:
            with urlopen(host + "/api/isolated/performance", timeout=5) as r:
                self.assertEqual(r.status, 200)
                report = json.load(r)
            self.assertEqual(report["mode"], "read_only")
            self.assertTrue(report["is_mock"])
            for route in (
                '/api/storage-cleanup',
                "/api/system-health", "/api/current-execution",
                "/api/overview", "/api/chart-desk", "/api/candles",
                "/api/fire", "/api/fire-preview",
                "/api/risk/checkpoints",
                "/api/learning",
                "/api/plugin/review/BTCUSD/" + "a" * 32,
                "/api/isolated/fire/XAUTUSD",
            ):
                with self.subTest(route=route):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(host + route, timeout=5)
                    self.assertEqual(error.exception.code, 404)
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(host + "/api/fire",
                                data=b"", method="POST"), timeout=5)
            self.assertEqual(error.exception.code, 405)

    def test_protected_ports_and_implicit_broker_access_rejected(self):
        for args in (
            ["--port", "18766"], ["--port", "8765"],
            ["--port", "18767"], ["--port", "18768"], ["--port", "18769"],
            ["--port", "0"], ["--port", "65536"],
            ["--broker-readonly"],
            ["--broker-readonly", "--ack-demo-readonly"],
            ["--data-root", "/tmp/synthetic"],
        ):
            with self.subTest(args=args):
                with self.assertRaises(SystemExit) as exc:
                    parse_args(args)
                self.assertEqual(exc.exception.code, 2)

    def test_check_only_does_not_instantiate_accounts_or_listen(self):
        with patch("tradebot.nexus_staging.build_state") as state:
            with patch("tradebot.nexus_staging.ThreadingHTTPServer") as server:
                self.assertEqual(main(["--port", "18867", "--check-only"]), 0)
            state.assert_not_called()
            server.assert_not_called()

    def test_real_mode_only_constructs_independent_readers(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "data"
            keys = Path(temp) / "credentials"
            keys.mkdir()
            (root / "btc-isolated").mkdir(parents=True)
            (root / "gold-isolated").mkdir()
            with patch.dict("os.environ", {
                "DELTA_DEMO_API_KEY": "placeholder-parent-key",
                "DELTA_DEMO_API_SECRET": "placeholder-parent-secret",
            }):
                with patch("tradebot.isolated_dashboard.IsolatedAccountsDashboard"
                           ) as reader:
                    state = build_state(
                        broker_readonly=True, data_root=root, key_dir=keys)
                reader.assert_called_once_with(root, key_dir=keys)
            self.assertIs(state.isolated_accounts, reader.return_value)
            self.assertFalse(state.snapshot()["trade_authorized"])
            with patch.dict("os.environ", {}, clear=True):
                with self.assertRaisesRegex(ValueError, "parent identity"):
                    build_state(broker_readonly=True, data_root=root, key_dir=keys)

    def test_symlink_and_missing_isolated_folder_rejected(self):
        with TemporaryDirectory() as temp:
            root = Path(temp) / "data"
            keys = Path(temp) / "keys"
            keys.mkdir()
            root.mkdir()
            (root / "btc-isolated").mkdir()
            with patch.dict("os.environ", {
                "DELTA_DEMO_API_KEY": "placeholder",
                "DELTA_DEMO_API_SECRET": "placeholder",
            }):
                with self.assertRaisesRegex(ValueError, "isolated child"):
                    build_state(broker_readonly=True, data_root=root, key_dir=keys)


if __name__ == "__main__":
    unittest.main()
