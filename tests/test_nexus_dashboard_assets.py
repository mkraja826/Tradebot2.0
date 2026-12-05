"""NexusTrade dashboard integration checks: offline and read-only."""
from importlib.resources import files
import unittest

from tradebot.dashboard import ASSET_TYPES


class NexusTradeAssetTests(unittest.TestCase):
    def test_date_helper_is_allowlisted_as_javascript(self):
        self.assertEqual(
            ASSET_TYPES["/nexus-date-ranges.js"],
            ("nexus-date-ranges.js", "text/javascript; charset=utf-8"),
        )

    def test_html_loads_date_helper_before_performance(self):
        root = files("tradebot").joinpath("dashboard_static")
        html = root.joinpath("index.html").read_text(encoding="utf-8")
        self.assertLess(
            html.index('src="/nexus-date-ranges.js"'),
            html.index('src="/performance.js"'),
        )

    def test_date_helper_is_read_only_and_has_no_network_or_orders(self):
        root = files("tradebot").joinpath("dashboard_static")
        js = root.joinpath("nexus-date-ranges.js").read_text(encoding="utf-8")
        for forbidden in ("fetch(", "XMLHttpRequest", "WebSocket(", "place_order",
                          "submit_order", "api_key", "api_secret"):
            self.assertNotIn(forbidden, js)
        self.assertIn("verifiedSubset", js)
        self.assertIn("resolveRange", js)

    def test_current_day_trade_filter_is_capped_to_signed_evidence(self):
        root = files("tradebot").joinpath("dashboard_static")
        js = root.joinpath("performance.js").read_text(encoding="utf-8")
        self.assertIn("Math.min(Date.parse(range.endExclusiveUTC),latest)", js)
        self.assertIn("Selected dates exceed complete signed broker history", js)
        self.assertIn("seven-day summary above are NOT date-filtered", js)

    def test_filtered_profitability_requires_complete_trade_rows(self):
        root = files("tradebot").joinpath("dashboard_static")
        js = root.joinpath("performance.js").read_text(encoding="utf-8")
        self.assertIn("data.history_truncated!==true", js)
        self.assertIn("data.fire_trade_count_in_window===allTrades.length", js)
        self.assertIn("Filtered trade profitability withheld", js)
        self.assertIn("tradeRowsComplete", js)

    def test_official_inception_wallet_is_not_unconditionally_reported(self):
        import tradebot.isolated_performance as perf
        from datetime import datetime, timezone

        self.assertEqual(
            datetime.fromtimestamp(
                perf.OFFICIAL_INCEPTION_US / 1_000_000, timezone.utc
            ).isoformat(),
            "2026-11-30T18:30:00+00:00",
        )
        source = files("tradebot").joinpath(
            "isolated_performance.py"
        ).read_text(encoding="utf-8")
        self.assertIn("if recent_start_us <= OFFICIAL_INCEPTION_US:", source)
        self.assertIn("broker.wallet_postings(OFFICIAL_INCEPTION_US, recent_start_us)", source)
        self.assertIn('"history_unavailable"', source)
        self.assertIn("OFFICIAL_MAX_HISTORY_DAYS = 30", source)

    def test_dashboard_withholds_missing_inception_wallet(self):
        js = files("tradebot").joinpath(
            "dashboard_static", "performance.js"
        ).read_text(encoding="utf-8")
        self.assertIn('inceptionWallet?.status==="verified_posted_cashflow"', js)
        self.assertIn("Complete official inception-to-date broker wallet history", js)
        self.assertIn("periodStart>=inception", js)

    def test_experimental_period_trade_aggregates_are_withheld(self):
        js = files("tradebot").joinpath(
            "dashboard_static", "performance.js"
        ).read_text(encoding="utf-8")
        self.assertIn("if(windowStart>=inception)", js)
        self.assertIn("Official seven-day trade aggregates withheld", js)
        self.assertIn("pre-December experimental activity", js)

    def test_daily_ist_wallet_section_is_read_only_and_fail_closed(self):
        root = files("tradebot").joinpath("dashboard_static")
        js = root.joinpath("performance.js").read_text(encoding="utf-8")
        self.assertIn("official_ist_daily_wallet", js)
        self.assertIn('data.official_since_inception_status==="complete_signed_history"', js)
        self.assertIn("View \"+istDays.length+\" daily signed wallet records (IST)", js)
        self.assertIn('day.status==="verified_posted_cashflow"', js)
        self.assertIn('"WITHHELD"', js)

    def test_official_wallet_period_controls_keep_engine_read_only(self):
        root = files("tradebot").joinpath("dashboard_static")
        html = root.joinpath("index.html").read_text(encoding="utf-8")
        js = root.joinpath("performance.js").read_text(encoding="utf-8")
        date_js = root.joinpath("nexus-date-ranges.js").read_text(encoding="utf-8")
        for field in ("nexus-wallet-7d", "nexus-wallet-30d",
                      "nexus-wallet-start", "nexus-wallet-end",
                      "nexus-wallet-apply"):
            self.assertIn('id="' + field + '"', html)
        self.assertIn("aggregateWalletDays", date_js)
        self.assertIn("aggregateWalletDays(", js)
        self.assertIn('selectedWallet.status==="verified_posted_cashflow"', js)
        self.assertIn("Missing or unclassified signed history", js)
        self.assertNotIn("place_order(", date_js)

    def test_verified_trade_cohort_uses_signed_receipt_coverage(self):
        root = files("tradebot").joinpath("dashboard_static")
        js = root.joinpath("performance.js").read_text(encoding="utf-8")
        helper = root.joinpath("nexus-date-ranges.js").read_text(encoding="utf-8")
        self.assertIn("official_trade_cohorts", js)
        self.assertIn("aggregateTradeCohorts", helper)
        self.assertIn("Recorded request date (IST), NOT realized P&L", js)
        self.assertIn("Complete signed FIRE receipts and broker history for ", js)
        source = files("tradebot").joinpath(
            "isolated_performance.py").read_text(encoding="utf-8")
        self.assertIn("def _verified_trade_cohorts(", source)
        self.assertIn('"date_basis": "fire_request_recorded_at_ist"', source)
        self.assertIn('"is_full_strategy_profitability": False', source)
        self.assertIn('if truncated:', source)

    def test_extended_trade_cohorts_require_read_only_complete_evidence(self):
        source = files("tradebot").joinpath(
            "isolated_performance.py").read_text(encoding="utf-8")
        js = files("tradebot").joinpath(
            "dashboard_static", "performance.js"
        ).read_text(encoding="utf-8")
        self.assertIn("def _read_official_trades(", source)
        self.assertIn("MAX_OFFICIAL_LEDGER_SCAN = 4096", source)
        self.assertIn("MAX_OFFICIAL_RECEIPTS = 144", source)
        self.assertIn("def _official_trade_history(", source)
        self.assertIn('"official_trade_history_status": official_trade_status', source)
        self.assertIn("official_trade_history_status", js)
        self.assertIn("Recent seven-day results remain independent", js)

    def test_read_only_provenance_separates_december_cohorts_from_wallet_postings(self):
        source = files("tradebot").joinpath(
            "isolated_performance.py").read_text(encoding="utf-8")
        ui = files("tradebot").joinpath(
            "dashboard_static", "performance.js"
        ).read_text(encoding="utf-8")
        self.assertIn('"official_wallet_date_basis":"signed_broker_posting_time"', source)
        self.assertIn('"official_wallet_can_include_carry_in_settlements":True', source)
        self.assertIn('"official_trade_excludes_pre_inception_requests":True', source)
        self.assertIn('"inception_policy": "exclude_requests_recorded_before_dec_1_ist"', source)
        self.assertIn("pre-inception requests excluded even if they close later", ui)
        self.assertIn("carry-in settlements, open-position fees and funding", ui)
        self.assertIn("These two results must not be compared as equal P&L", ui)

    def test_history_limit_is_disclosed(self):
        root = files("tradebot").joinpath("dashboard_static")
        html = root.joinpath("index.html").read_text(encoding="utf-8")
        self.assertIn("Selected 7-day, 30-day and custom IST wallet reports use signed broker days only", html)


if __name__ == "__main__":
    unittest.main()
