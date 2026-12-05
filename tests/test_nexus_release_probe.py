"""Offline release-gate tests: no broker, VM, shell or network access."""
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import json
import unittest

from scripts import verify_nexustrade_dashboard_endpoint as probe


def fixture():
    now = datetime.now(timezone.utc).isoformat()
    accounts = {}
    for name, symbol in (("BTC", "BTCUSD"), ("GOLD", "XAUTUSD")):
        accounts[name] = {
            "status": "complete_broker_window",
            "symbol": symbol,
            "official_inception": "2026-11-30T18:30:00+00:00",
            "official_wallet_date_basis": "signed_broker_posting_time",
            "official_trade_date_basis": "fire_request_recorded_at_ist",
            "official_trade_excludes_pre_inception_requests": True,
            "window_start": "2026-12-01T00:00:00+00:00",
            "as_of": now,
            "official_since_inception_status": "complete_signed_history",
            "official_trade_history_status": "complete_signed_official_trade_cohorts",
        }
    return {
        "mode": "read_only",
        "source": "isolated_signed_broker_performance",
        "checked_at": now,
        "stale": False,
        "accounts": accounts,
    }


def fake_data(payload, *, api_mime="application/json", missing=None):
    def getter(base, path, timeout, limit):
        if missing == path:
            raise probe.ProbeError(path + ": HTTP 404")
        if path.endswith(".js"):
            return "text/javascript", b"// stub only"
        return api_mime, json.dumps(payload).encode("utf-8")
    return getter


class EndpointReleaseProbeTests(unittest.TestCase):
    def test_accepts_complete_isolated_read_only_schema_without_leaking_figures(self):
        with patch.object(probe, "_get", side_effect=fake_data(fixture())) as getter:
            result = probe.verify("http://127.0.0.1:18766")
        self.assertEqual(getter.call_count, 3)
        self.assertEqual(result["result"], "endpoint_schema_verified")
        self.assertEqual(set(result["accounts"]), {"BTC", "GOLD"})
        self.assertFalse(result["verified_account_profitability"])
        self.assertNotIn("wallet_balance", json.dumps(result))
        self.assertNotIn("api_key", json.dumps(result))

    def test_rejects_missing_asset_and_missing_api(self):
        for path in ("/performance.js", "/nexus-date-ranges.js",
                     "/api/isolated/performance"):
            with self.subTest(path=path), patch.object(
                    probe, "_get", side_effect=fake_data(fixture(), missing=path)):
                with self.assertRaisesRegex(probe.ProbeError, "HTTP 404"):
                    probe.verify("http://127.0.0.1:18766")

    def test_rejects_login_html_at_json_endpoint(self):
        with patch.object(probe, "_get", side_effect=fake_data(
                fixture(), api_mime="text/html")):
            with self.assertRaisesRegex(probe.ProbeError, "returned text/html"):
                probe.verify("https://tradingbot.micirql.com")

    def test_rejects_incomplete_isolation_or_evidence(self):
        cases = [
            lambda x: x["accounts"].pop("GOLD"),
            lambda x: x["accounts"]["BTC"].update(symbol="XAUTUSD"),
            lambda x: x["accounts"]["GOLD"].update(status="loading"),
            lambda x: x.update(stale=True),
            lambda x: x["accounts"]["BTC"].update(
                official_inception="2026-12-01T00:00:00Z"),
            lambda x: x["accounts"]["GOLD"].update(
                official_trade_excludes_pre_inception_requests=False),
            lambda x: x["accounts"]["GOLD"].update(
                official_wallet_date_basis="unknown"),
            lambda x: x["accounts"]["BTC"].update(
                as_of=(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()),
        ]
        for mutation in cases:
            with self.subTest(mutation=mutation):
                payload=fixture()
                mutation(payload)
                with patch.object(probe, "_get", side_effect=fake_data(payload)):
                    with self.assertRaises(probe.ProbeError):
                        probe.verify("http://127.0.0.1:18766")

    def test_rejects_stale_or_missing_signed_evidence_provenance(self):
        def stale_checked(payload):
            payload["checked_at"] = (
                datetime.now(timezone.utc)-timedelta(minutes=30)).isoformat()
        def stale_account(payload):
            payload["accounts"]["GOLD"]["as_of"] = (
                datetime.now(timezone.utc)-timedelta(minutes=30)).isoformat()
        cases = [
            stale_checked, stale_account,
            lambda x: x["accounts"]["BTC"].pop(
                "official_since_inception_status"),
            lambda x: x["accounts"]["GOLD"].pop(
                "official_trade_history_status"),
            lambda x: x["accounts"]["GOLD"].update(
                official_trade_history_status="unknown"),
        ]
        for mutate in cases:
            with self.subTest(mutate=mutate):
                payload = fixture()
                mutate(payload)
                with patch.object(probe, "_get", side_effect=fake_data(payload)):
                    with self.assertRaises(probe.ProbeError):
                        probe.verify("http://127.0.0.1:18766")

    def test_explicitly_unavailable_history_is_disclosed_not_invented(self):
        payload=fixture()
        payload["accounts"]["GOLD"].update(
            official_trade_history_status="official_trade_evidence_unavailable",
            official_since_inception_status="history_unavailable")
        with patch.object(probe, "_get", side_effect=fake_data(payload)):
            result=probe.verify("http://127.0.0.1:18766")
        self.assertEqual(result["accounts"]["GOLD"]["historical_trades"],
                         "official_trade_evidence_unavailable")
        self.assertFalse(result["verified_account_profitability"])

    def test_rejects_unsafe_origin_forms(self):
        for url in ("file:///etc/passwd", "http://user:pass@127.0.0.1",
                    "http://127.0.0.1/some/path", "http://127.0.0.1?key=x"):
            with self.subTest(url=url), self.assertRaises(probe.ProbeError):
                probe.verify(url)


if __name__ == "__main__":
    unittest.main()
