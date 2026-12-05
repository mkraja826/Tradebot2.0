"""NexusTrade isolated CI staging: real HTTP routes, synthetic evidence only.

The server is a loopback ephemeral fixture and never constructs DashboardData,
DeltaDemo, FIRE controllers, real subaccounts, or any credential loader.
"""
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import unittest

from tradebot.dashboard import create_handler
from scripts.verify_nexustrade_dashboard_endpoint import verify


class Snapshot:
    def __init__(self, payload):
        self.payload = payload
        self.read_count = 0

    def snapshot(self):
        self.read_count += 1
        return self.payload


class NexusStagingPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Deliberately mock account data: it is NOT live broker verification.
        now = datetime.now(timezone.utc)
        stamp = now.isoformat()
        start = (now - timedelta(days=7)).isoformat()
        accounts = {
            key: {
                "status": "complete_broker_window",
                "symbol": symbol,
                "as_of": stamp, "window_start": start,
                "official_inception": "2026-11-30T18:30:00+00:00",
                "official_wallet_date_basis": "signed_broker_posting_time",
                "official_trade_date_basis": "fire_request_recorded_at_ist",
                "official_trade_excludes_pre_inception_requests": True,
                # Unavailable is a valid synthetic state; do not invent
                # verified broker metrics or attach financial amounts.
                "official_since_inception_status": "history_unavailable",
                "official_trade_history_status": "official_trade_evidence_unavailable",
                "official_since_inception_wallet": None,
                "official_trade_cohorts": None,
            }
            for key, symbol in (("BTC", "BTCUSD"), ("GOLD", "XAUTUSD"))
        }
        performance = Snapshot({
            "mode": "read_only",
            "source": "isolated_signed_broker_performance",
            "checked_at": stamp,
            "accounts": accounts,
        })
        overview = Snapshot({
            "mode": "read_only", "source": "isolated_child_accounts",
            "checked_at": stamp, "accounts": {
                "BTC": {"status": "mock_only"},
                "GOLD": {"status": "mock_only"},
            }
        })
        overview.performance = performance
        cls.performance = performance
        cls.overview = overview
        # There is no FIRE controller. If a POST reaches trade dispatch,
        # this fixture and the test fail rather than placing an order.
        state = SimpleNamespace(isolated_accounts=overview,
                                snapshot=lambda: {"mode": "read_only"})
        cls.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), create_handler(state, read_only=True))
        cls.host = "http://127.0.0.1:" + str(cls.server.server_port)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_full_release_probe_uses_real_loopback_http_with_mock_data(self):
        result = verify(self.host)
        self.assertEqual(result["result"], "endpoint_schema_verified")
        self.assertEqual(set(result["accounts"]), {"BTC", "GOLD"})
        self.assertEqual(result["accounts"]["GOLD"]["historical_wallet"],
                         "history_unavailable")
        self.assertEqual(result["accounts"]["BTC"]["historical_trades"],
                         "official_trade_evidence_unavailable")
        self.assertFalse(result["verified_account_profitability"])
        self.assertGreater(self.performance.read_count, 0)

    def test_isolated_overview_is_served_without_broker_access(self):
        with urlopen(self.host + "/api/isolated/overview", timeout=5) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.headers.get_content_type(), "application/json")
            data = json.load(r)
        self.assertEqual(data["mode"], "read_only")
        self.assertEqual(set(data["accounts"]), {"BTC", "GOLD"})

    def test_all_legacy_fire_posts_return_405_without_dispatch(self):
        before = self.performance.read_count
        for path in (
            "/api/fire", "/api/fire-preview", "/api/fire/XAUTUSD",
            "/api/fire-preview/XAUTUSD",
            "/api/plugin/fire/BTCUSD/" + "a" * 32,
            "/api/plugin/fire/XAUTUSD/" + "a" * 32,
            "/api/unrecognized-future-write",
        ):
            with self.subTest(path=path):
                req = Request(
                    self.host + path, data=b"", method="POST",
                    headers={"Origin": self.host,
                             "X-Tradebot-Action": "fire-execute",
                             "Sec-Fetch-Site": "same-origin"})
                with self.assertRaises(HTTPError) as raised:
                    urlopen(req, timeout=5)
                self.assertEqual(raised.exception.code, 405)
        self.assertEqual(self.performance.read_count, before)

    def test_static_frontend_assets_load_from_real_http_server(self):
        for path in ("/", "/performance.js",
                     "/nexus-date-ranges.js", "/workspace.css"):
            with self.subTest(path=path):
                with urlopen(self.host + path, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertGreater(len(r.read(100)), 0)


if __name__ == "__main__":
    unittest.main()
