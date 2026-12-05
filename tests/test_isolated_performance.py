"""No fabricated P&L: signed broker cashflow and strict closed-FIRE evidence."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json
import sqlite3
import unittest

from tradebot.dashboard import create_handler
from tradebot.delta import DEMO_API
from tradebot.isolated_performance import (
    _cashflows, _cashflow_buckets, _trade_distribution,
    collect_account_performance, IsolatedPerformanceDashboard)
from tradebot.fire_reconciliation import ReconciliationError


class CompleteReadOnlyBroker:
    base_url=DEMO_API
    allow_orders=False

    def __init__(self, now):
        self.now=now
        self.calls=[]

    def _request(self, method, path, **kwargs):
        self.calls.append((method,path))
        if method != "GET":
            raise AssertionError("Financial dashboard may only GET")
        if path == "/v2/products/BTCUSD":
            return {"result":{"id":12,"symbol":"BTCUSD",
                "contract_type":"perpetual_futures"}}
        raise ValueError("Unexpected fake GET")

    def product_fills(self, product_id, *, start_time_us, end_time_us):
        assert product_id == 12
        assert end_time_us - start_time_us == 7*86400*1000000
        return []

    def wallet_postings(self,start,end):
        assert end-start == 7*86400*1000000
        stamp=int((self.now-timedelta(minutes=40)).timestamp()*1000000)
        result=[]
        for i,(kind,amount) in enumerate((
            ("cashflow","15.00"), ("commission","-1.00"),
            ("funding","0.20"),("sub_account_transfer","500"),
            ("external_deposit","1000"))):
            result.append({"id":str(500+i),"created_at":stamp+i,
                "asset_symbol":"USD","transaction_type":kind,
                "amount":amount, "product_id":None,"meta_data":{}})
        return result


class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"btc-isolated"
        self.root.mkdir()
        self.now=datetime(2026,11,23,8,0,tzinfo=timezone.utc)
        with sqlite3.connect(self.root/"fire-ops.sqlite") as db:
            db.execute("CREATE TABLE fire_requests("
                       "press TEXT,created_at TEXT,status TEXT,result TEXT)")
            for i,(status,details) in enumerate((
                ("rejected_no_order",{"orders_submitted":False}),
                ("protected_active",{"contracts":2,"direction":"LONG",
                                    "broker_order_id":100}),
                ("flat_verified",{"contracts":1,"direction":"SHORT",
                                  "broker_order_id":101}))):
                stamp=(self.now-timedelta(hours=i+1)).isoformat()
                db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                    (format(i+1,"032x"),stamp,status,json.dumps(details)))

    def test_signed_wallet_cashflows_exclude_transfers_and_deposits(self):
        broker=CompleteReadOnlyBroker(self.now)
        report=collect_account_performance(
            broker,self.root,"BTCUSD",now=self.now)
        self.assertEqual(report["status"],"complete_broker_window")
        self.assertEqual(report["window_days"],7)
        self.assertEqual(report["official_wallet_date_basis"],
                         "signed_broker_posting_time")
        self.assertTrue(report["official_wallet_can_include_carry_in_settlements"])
        self.assertEqual(report["official_trade_date_basis"],
                         "fire_request_recorded_at_ist")
        self.assertTrue(report["official_trade_excludes_pre_inception_requests"])
        for key in ("last_24h","last_7d"):
            wallet=report["wallet"][key]
            self.assertEqual(wallet["status"],"verified_posted_cashflow")
            self.assertEqual(Decimal(wallet["posted_net_usd"]),Decimal("14.20"))
            self.assertEqual(Decimal(wallet["gross_cashflow_usd"]),Decimal("15.00"))
            self.assertEqual(Decimal(wallet["fees_usd"]),Decimal("-1.00"))
            self.assertEqual(Decimal(wallet["funding_usd"]),Decimal("0.20"))
            self.assertEqual(wallet["excluded_external_transfers"],2)
            self.assertFalse(wallet["is_verified_trade_pnl"])
            self.assertFalse(wallet["is_strategy_attributed"])
        self.assertEqual(report["fire_trade_count_in_window"],3)
        self.assertEqual(report["broker_reconciled_closed_trades"],0)
        self.assertIsNone(report["verified_subset_net_usd"])
        self.assertIsNone(report["verified_subset_win_rate_pct"])
        self.assertFalse(report["is_account_net_realized_pnl"])
        self.assertTrue(any(r["reconciliation_status"]=="no_order"
                            for r in report["trade_rows"]))
        self.assertTrue(any(r["reconciliation_status"]=="unverified"
                            for r in report["trade_rows"]))
        self.assertTrue(any(r["reconciliation_status"]=="position_open_or_unresolved"
                            for r in report["trade_rows"]))
        self.assertTrue(all(method=="GET" for method,_ in broker.calls))
        self.assertNotIn("broker_order_id",json.dumps(report))

    def test_official_december_1_wallet_excludes_experimental_postings(self):
        """Signed broker wallet totals start at midnight IST on 1 December."""
        from tradebot.isolated_performance import OFFICIAL_INCEPTION_US

        class BoundaryBroker(CompleteReadOnlyBroker):
            def wallet_postings(self, start, end):
                assert end - start == 7 * 86400 * 1000000
                postings = (
                    (OFFICIAL_INCEPTION_US - 1, "100.00"),
                    (OFFICIAL_INCEPTION_US, "20.00"),
                    (OFFICIAL_INCEPTION_US + 1000000, "-3.00"),
                )
                return [
                    {"id": str(800 + i), "created_at": stamp,
                     "asset_symbol": "USD", "transaction_type": "cashflow",
                     "amount": amount, "product_id": None, "meta_data": {}}
                    for i, (stamp, amount) in enumerate(postings)
                ]

        now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
        report = collect_account_performance(
            BoundaryBroker(now), self.root, "BTCUSD", now=now)
        self.assertEqual(
            report["official_inception"], "2026-11-30T18:30:00+00:00")
        official = report["official_since_inception_wallet"]
        self.assertIsNotNone(official)
        self.assertEqual(official["status"], "verified_posted_cashflow")
        self.assertEqual(Decimal(official["posted_net_usd"]), Decimal("17"))
        self.assertEqual(
            Decimal(report["wallet"]["last_7d"]["posted_net_usd"]),
            Decimal("117"))
        self.assertFalse(official["is_verified_trade_pnl"])
        self.assertFalse(official["is_strategy_attributed"])
        self.assertEqual(
            [r["date_ist"] for r in report["official_ist_daily_wallet"]],
            ["2026-12-01", "2026-12-02"])
        self.assertEqual(Decimal(
            report["official_ist_daily_wallet"][1]["posted_net_usd"]),
            Decimal("0"))

    def test_official_inception_total_is_withheld_without_complete_window(self):
        """7-day-only history cannot establish a longer inception-to-date total."""
        before = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
        after = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
        for now in (before, after):
            with self.subTest(now=now):
                report = collect_account_performance(
                    CompleteReadOnlyBroker(now), self.root, "BTCUSD", now=now)
                self.assertIsNone(report["official_since_inception_wallet"])

    def test_extended_inception_wallet_deduplicates_signed_gap_boundary(self):
        """When 7d rolls past Dec 1, fetch gap and count shared ID once."""
        from tradebot.isolated_performance import OFFICIAL_INCEPTION_US
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        end = int(now.timestamp() * 1_000_000)
        recent_start = end - 7 * 86400 * 1_000_000

        def item(id_, stamp, amount):
            return {"id": str(id_), "created_at": stamp,
                    "asset_symbol": "USD", "transaction_type": "cashflow",
                    "amount": amount, "product_id": None, "meta_data": {}}

        overlap = item(900, recent_start, "1.00")

        class ExtendedBroker(CompleteReadOnlyBroker):
            def __init__(self):
                super().__init__(now)
                self.windows = []

            def wallet_postings(self, start, finish):
                self.windows.append((start, finish))
                if (start, finish) == (recent_start, end):
                    return [overlap, item(901, end - 3600 * 1_000_000, "2.00")]
                if (start, finish) == (OFFICIAL_INCEPTION_US, recent_start):
                    return [item(902, OFFICIAL_INCEPTION_US, "5.00"), overlap]
                raise AssertionError("Unexpected wallet window")

        broker = ExtendedBroker()
        report = collect_account_performance(
            broker, self.root, "BTCUSD", now=now)
        self.assertEqual(
            broker.windows,
            [(recent_start, end), (OFFICIAL_INCEPTION_US, recent_start)])
        self.assertEqual(report["official_since_inception_status"],
                         "complete_signed_history")
        self.assertEqual(Decimal(
            report["official_since_inception_wallet"]["posted_net_usd"]),
            Decimal("8.00"))
        self.assertEqual(Decimal(report["wallet"]["last_7d"]["posted_net_usd"]),
                         Decimal("3.00"))
        self.assertEqual(report["official_since_inception_wallet"]
                         ["included_postings"], 3)
        self.assertEqual(len(report["official_ist_daily_wallet"]), 12)
        self.assertEqual(Decimal(
            report["official_ist_daily_wallet"][0]["posted_net_usd"]),
            Decimal("5"))
        self.assertTrue(all(method == "GET" for method, _ in broker.calls))

    def test_bad_extended_history_withholds_total_but_keeps_recent_report(self):
        """An incomplete or out-of-range gap cannot create an official total."""
        from tradebot.isolated_performance import OFFICIAL_INCEPTION_US
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        end = int(now.timestamp() * 1_000_000)
        recent_start = end - 7 * 86400 * 1_000_000

        class InvalidGapBroker(CompleteReadOnlyBroker):
            def wallet_postings(self, start, finish):
                if start == recent_start and finish == end:
                    return super().wallet_postings(start, finish)
                if start == OFFICIAL_INCEPTION_US and finish == recent_start:
                    return [{"id":"900", "created_at":OFFICIAL_INCEPTION_US - 1,
                             "asset_symbol":"USD", "transaction_type":"cashflow",
                             "amount":"999.00", "product_id":None,"meta_data":{}}]
                raise AssertionError("Unexpected gap")

        report = collect_account_performance(
            InvalidGapBroker(now), self.root, "BTCUSD", now=now)
        self.assertEqual(report["status"], "complete_broker_window")
        self.assertEqual(report["official_since_inception_status"],
                         "history_unavailable")
        self.assertIsNone(report["official_since_inception_wallet"])
        self.assertIsNone(report["official_ist_daily_wallet"])
        self.assertEqual(Decimal(report["wallet"]["last_7d"]["posted_net_usd"]),
                         Decimal("14.20"))

    def test_official_history_horizon_fails_closed(self):
        """A 30d retrieval cap must not be misrepresented as full inception."""
        now = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)
        broker = CompleteReadOnlyBroker(now)
        report = collect_account_performance(
            broker, self.root, "BTCUSD", now=now)
        self.assertEqual(report["official_since_inception_status"],
                         "history_horizon_exceeded")
        self.assertIsNone(report["official_since_inception_wallet"])

    def test_official_ist_daily_buckets_respect_midnight_and_unknown_postings(self):
        """Complete signed days partition at 00:00 IST, never at UTC midnight."""
        from tradebot.isolated_performance import (
            OFFICIAL_INCEPTION_US, _official_ist_day_buckets)
        day = 86400 * 1_000_000
        start = OFFICIAL_INCEPTION_US
        postings = [
            {"at_us": start, "asset":"USD", "type":"cashflow", "amount":"5"},
            {"at_us": start + day - 1, "asset":"USD",
             "type":"commission", "amount":"-1"},
            {"at_us": start + day, "asset":"USD",
             "type":"cashflow", "amount":"9"},
            {"at_us": start + day + 1, "asset":"USD",
             "type":"mystery", "amount":"999"},
            {"at_us": start + 2 * day, "asset":"USD",
             "type":"funding", "amount":"-2"},
        ]
        buckets = _official_ist_day_buckets(
            postings, end_us=start + 2 * day + 30 * 1_000_000)
        self.assertEqual([b["date_ist"] for b in buckets],
                         ["2026-12-01", "2026-12-02", "2026-12-03"])
        self.assertEqual(Decimal(buckets[0]["posted_net_usd"]), Decimal("4"))
        self.assertEqual(buckets[1]["status"], "unclassified_postings")
        self.assertIsNone(buckets[1]["posted_net_usd"])
        self.assertEqual(Decimal(buckets[2]["posted_net_usd"]), Decimal("-2"))
        self.assertFalse(buckets[0]["partial"])
        self.assertFalse(buckets[1]["partial"])
        self.assertTrue(buckets[2]["partial"])
        self.assertTrue(all(not b["is_verified_trade_pnl"] for b in buckets))

    def test_reconciled_trade_cohorts_use_attempt_day_without_faking_daily_pnl(self):
        from tradebot.isolated_performance import (
            OFFICIAL_INCEPTION_US, _verified_trade_cohorts)
        day = 86400 * 1_000_000
        start = OFFICIAL_INCEPTION_US - day
        end = OFFICIAL_INCEPTION_US + 2 * day
        def row(stamp, pnl=None, status="unverified"):
            return {"time":datetime.fromtimestamp(
                stamp / 1_000_000, timezone.utc).isoformat(),
                "is_net_realized_pnl":pnl is not None,
                "reconciliation_status":status,
                "net_realized_pnl_usd":pnl}
        outcome = _verified_trade_cohorts([
            row(OFFICIAL_INCEPTION_US - 1000000, "999",
                "broker_reconciled"),  # experiment omitted
            row(OFFICIAL_INCEPTION_US, "2.50", "broker_reconciled"),
            row(OFFICIAL_INCEPTION_US + 1_000_000, "-1.25",
                "broker_reconciled"),
            row(OFFICIAL_INCEPTION_US + day, None, "no_order"),
            row(OFFICIAL_INCEPTION_US + day + 1_000_000, None,
                "unverified"),
        ], start_us=start, end_us=end, truncated=False)
        self.assertEqual(outcome["status"], "complete_bounded_receipt_history")
        self.assertEqual(outcome["date_basis"], "fire_request_recorded_at_ist")
        self.assertEqual(outcome["inception_policy"],
                         "exclude_requests_recorded_before_dec_1_ist")
        self.assertFalse(outcome["is_account_net_realized_pnl"])
        self.assertEqual([x["date_ist"] for x in outcome["days"]],
                         ["2026-12-01", "2026-12-02"])
        first, second = outcome["days"]
        self.assertEqual(first["verified_closed_trades"], 2)
        self.assertEqual(first["verified_wins"], 1)
        self.assertEqual(first["verified_losses"], 1)
        self.assertEqual(Decimal(first["verified_subset_net_usd"]),
                         Decimal("1.25"))
        self.assertEqual(second["recorded_attempts"], 2)
        self.assertEqual(second["no_order"], 1)
        self.assertEqual(second["unverified_or_open"], 1)
        self.assertIsNone(second["verified_subset_net_usd"])

    def test_bounded_receipt_overflow_withholds_trade_cohort_history(self):
        from tradebot.isolated_performance import (
            OFFICIAL_INCEPTION_US, _verified_trade_cohorts)
        result = _verified_trade_cohorts(
            [], start_us=OFFICIAL_INCEPTION_US, end_us=OFFICIAL_INCEPTION_US+1,
            truncated=True)
        self.assertEqual(result["status"], "incomplete_receipt_history")
        self.assertIsNone(result["days"])
        self.assertFalse(result["is_account_net_realized_pnl"])

    def test_official_cohorts_extend_beyond_seven_days_despite_old_experiments(self):
        """Read-only Dec 1 cohorts are not truncated by November attempts."""
        from tradebot.isolated_performance import (
            OFFICIAL_INCEPTION_US, _read_official_trades)
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        end = int(now.timestamp() * 1_000_000)
        recent_start = end - 7 * 86400 * 1_000_000
        with sqlite3.connect(self.root / "fire-ops.sqlite") as db:
            for i in range(160):
                at = datetime(2026, 11, 25, 1, tzinfo=timezone.utc) + timedelta(minutes=i)
                db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                    (format(1000+i, "032x"), at.isoformat(),
                     "rejected_no_order", json.dumps({"orders_submitted": False})))
            db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                (format(9991, "032x"), datetime(2026, 12, 2, 1,
                 tzinfo=timezone.utc).isoformat(),
                 "rejected_no_order", json.dumps({"orders_submitted": False})))
            db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                (format(9992, "032x"), datetime(2026, 12, 3, 2,
                 tzinfo=timezone.utc).isoformat(),
                 "protected_active", json.dumps({"contracts": 1})))

        class HistoricGetOnly(CompleteReadOnlyBroker):
            def __init__(self):
                super().__init__(now)
                self.history_queries = []

            def product_fills(self, product_id, *, start_time_us, end_time_us):
                self.history_queries.append(("fills", start_time_us, end_time_us))
                assert product_id == 12
                assert (start_time_us, end_time_us) in (
                    (recent_start, end), (OFFICIAL_INCEPTION_US, recent_start))
                return []

            def wallet_postings(self, start, finish):
                self.history_queries.append(("wallet", start, finish))
                if (start, finish) == (recent_start, end):
                    return super().wallet_postings(start, finish)
                assert (start, finish) == (OFFICIAL_INCEPTION_US, recent_start)
                return []

        broker = HistoricGetOnly()
        report = collect_account_performance(broker, self.root, "BTCUSD", now=now)
        self.assertEqual(report["status"], "complete_broker_window")
        self.assertEqual(report["official_trade_history_status"],
                         "complete_signed_official_trade_cohorts")
        cohort = report["official_trade_cohorts"]
        self.assertEqual(cohort["window_start"],
                         "2026-11-30T18:30:00+00:00")
        self.assertEqual(cohort["date_basis"], "fire_request_recorded_at_ist")
        self.assertEqual(sum(day["recorded_attempts"] for day in cohort["days"]), 2)
        self.assertEqual(sum(day["no_order"] for day in cohort["days"]), 1)
        self.assertEqual(sum(day["unverified_or_open"] for day in cohort["days"]), 1)
        self.assertEqual(sum(day["verified_closed_trades"] for day in cohort["days"]), 0)
        self.assertTrue(all(day["verified_subset_net_usd"] is None
                            for day in cohort["days"]))
        self.assertIn(("fills", OFFICIAL_INCEPTION_US, recent_start),
                      broker.history_queries)
        self.assertTrue(all(method == "GET" for method, _ in broker.calls))
        read, status = _read_official_trades(self.root, cutoff_us=end)
        self.assertEqual(status, "complete_official_receipts")
        self.assertEqual(len(read), 2)

    def test_bad_older_official_receipt_withholds_extended_cohorts(self):
        """A malformed Dec 2 receipt must never become an invented P&L."""
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        with sqlite3.connect(self.root / "fire-ops.sqlite") as db:
            db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                ("invalid", datetime(2026, 12, 2, 1,
                 tzinfo=timezone.utc).isoformat(),
                 "flat_verified", json.dumps({"contracts":1})))
        class HistoricGetOnly(CompleteReadOnlyBroker):
            def wallet_postings(self, start, end):
                if end - start == 7 * 86400 * 1_000_000:
                    return super().wallet_postings(start, end)
                return []
        report = collect_account_performance(
            HistoricGetOnly(now), self.root, "BTCUSD", now=now)
        self.assertEqual(report["status"], "complete_broker_window")
        self.assertEqual(report["official_trade_history_status"],
                         "official_trade_evidence_unavailable")
        self.assertEqual(report["official_trade_cohorts"]["status"],
                         "complete_bounded_receipt_history")
        # The fallback covers recent seven-day receipts only, never Dec 1.
        self.assertNotEqual(report["official_trade_cohorts"]["window_start"],
                            report["official_inception"])

    def test_signed_official_history_rejects_shared_broker_trade_evidence(self):
        """Two historical FIRE receipts cannot both claim the same signed IDs."""
        from tradebot.isolated_performance import OFFICIAL_INCEPTION_US
        now = datetime(2026, 12, 12, 12, tzinfo=timezone.utc)
        with sqlite3.connect(self.root / "fire-ops.sqlite") as db:
            for i in range(2):
                at = datetime(2026, 12, 2+i, 3, tzinfo=timezone.utc)
                db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                    (format(4001+i, "032x"), at.isoformat(),
                     "flat_verified", json.dumps({"contracts":1})))
        class EmptySignedHistory(CompleteReadOnlyBroker):
            def product_fills(self, product_id, *, start_time_us, end_time_us):
                assert product_id == 12
                return []
            def wallet_postings(self, start, end):
                if end-start == 7*86400*1_000_000:
                    return super().wallet_postings(start,end)
                return []
        for overlapping in (True, False):
            with self.subTest(overlapping=overlapping):
                def synthetic_verified_result(symbol,row,product,broker,
                                              fills,postings,start,end):
                    self.assertEqual(symbol, "BTCUSD")
                    self.assertEqual(start, OFFICIAL_INCEPTION_US)
                    self.assertEqual(end, int(now.timestamp()*1_000_000))
                    pnl = "10" if row["id"] == format(4001,"032x") else "-3"
                    claim = "same-signed-id" if overlapping else row["id"]
                    return ({
                        "time":row["created_at"],"is_net_realized_pnl":True,
                        "reconciliation_status":"broker_reconciled",
                        "net_realized_pnl_usd":pnl}, ((claim,), (claim,)))
                # Test only the ownership-conflict combiner; the real
                # _trade_result independently enforces signed order/fill
                # and wallet reconciliation on production reports.
                with patch("tradebot.isolated_performance._trade_result",
                           side_effect=synthetic_verified_result) as stub:
                    report = collect_account_performance(
                        EmptySignedHistory(now),self.root,"BTCUSD",now=now)
                self.assertEqual(stub.call_count, 2)
                days = report["official_trade_cohorts"]["days"]
                if overlapping:
                    self.assertEqual(sum(x["verified_closed_trades"]
                                         for x in days), 0)
                    self.assertEqual(sum(x["unverified_or_open"]
                                         for x in days), 2)
                    self.assertTrue(all(x["verified_subset_net_usd"] is None
                                        for x in days))
                else:
                    self.assertEqual(sum(x["verified_closed_trades"]
                                         for x in days), 2)
                    self.assertEqual(sum(
                        Decimal(x["verified_subset_net_usd"])
                        for x in days), Decimal("7"))

    def test_official_receipt_cap_withholds_entire_cohort(self):
        from tradebot.isolated_performance import (
            _read_official_trades, OFFICIAL_INCEPTION_US, MAX_OFFICIAL_RECEIPTS)
        with sqlite3.connect(self.root / "fire-ops.sqlite") as db:
            for i in range(MAX_OFFICIAL_RECEIPTS + 1):
                at = datetime(2026, 12, 2, 1, tzinfo=timezone.utc) + timedelta(seconds=i)
                db.execute("INSERT INTO fire_requests VALUES (?,?,?,?)",
                    (format(30000+i, "032x"), at.isoformat(),
                     "rejected_no_order", json.dumps({"orders_submitted": False})))
        rows, status = _read_official_trades(
            self.root, cutoff_us=OFFICIAL_INCEPTION_US + 3 * 86400 * 1_000_000)
        self.assertIsNone(rows)
        self.assertEqual(status, "official_receipt_limit_exceeded")

    def test_unknown_posting_category_never_becomes_zero_pnl(self):
        stamp=int(self.now.timestamp()*1000000)
        out=_cashflows([{"at_us":stamp,"asset":"USD","type":"mystery",
                         "amount":"9999"}],
            start_us=stamp-7*86400*1000000,end_us=stamp)
        self.assertEqual(out["last_7d"]["status"],"unclassified_postings")
        self.assertIsNone(out["last_7d"]["posted_net_usd"])

    def test_signed_cashflow_chart_buckets_equal_full_window(self):
        report=collect_account_performance(
            CompleteReadOnlyBroker(self.now),self.root,"BTCUSD",now=self.now)
        series=report["cashflow_series"]
        self.assertEqual(series["source"],"complete_signed_wallet_postings")
        self.assertFalse(series["is_verified_trade_pnl"])
        self.assertFalse(series["is_strategy_attributed"])
        self.assertEqual(len(series["last_24h"]),12)
        self.assertEqual(len(series["last_7d"]),7)
        for key in ("last_24h","last_7d"):
            parts=series[key]
            self.assertEqual(
                sum((Decimal(p["posted_net_usd"]) for p in parts),Decimal(0)),
                Decimal("14.20"))
            self.assertEqual(sum(p["included_postings"] for p in parts),3)
            self.assertEqual(sum(p["excluded_external_transfers"]
                                 for p in parts),2)
            self.assertTrue(all(not p["is_strategy_attributed"] for p in parts))
            self.assertTrue(parts[-1]["partial"])
        d=report["trade_distribution"]
        self.assertEqual(d["total"],3)
        self.assertEqual(d["counts"]["no_order"],1)
        self.assertEqual(d["counts"]["open_or_unresolved"],1)
        self.assertEqual(d["counts"]["unverified"],1)
        self.assertEqual(sum(d["counts"].values()),3)
        self.assertFalse(d["is_win_rate"])

    def test_unclassified_bucket_suppresses_amount_and_retains_other_buckets(self):
        end=int(self.now.timestamp()*1_000_000)
        out=_cashflow_buckets([
            {"at_us":end-3600*1_000_000,"asset":"USD",
             "type":"mystery","amount":"5000"},
            {"at_us":end-8*3600*1_000_000,"asset":"USD",
             "type":"cashflow","amount":"-2.5"}],
            start_us=end-7*86400*1_000_000,end_us=end)
        hourly=out["last_24h"]
        self.assertEqual(hourly[-1]["status"],"unclassified_postings")
        self.assertIsNone(hourly[-1]["posted_net_usd"])
        self.assertEqual(hourly[-4]["status"],"verified_posted_cashflow")
        self.assertEqual(Decimal(hourly[-4]["posted_net_usd"]),Decimal("-2.5"))
        self.assertEqual(out["last_7d"][-1]["status"],"unclassified_postings")

    def test_trade_distribution_counts_verified_and_unverified_separately(self):
        rows=[
            {"is_net_realized_pnl":True,"net_realized_pnl_usd":"2"},
            {"is_net_realized_pnl":True,"net_realized_pnl_usd":"-1"},
            {"is_net_realized_pnl":True,"net_realized_pnl_usd":"0"},
            {"is_net_realized_pnl":False,"reconciliation_status":"no_order"},
            {"is_net_realized_pnl":False,
             "reconciliation_status":"position_open_or_unresolved"},
            {"is_net_realized_pnl":False,"reconciliation_status":"unverified"},
        ]
        d=_trade_distribution(rows)
        self.assertEqual(d["total"],6)
        self.assertTrue(all(v==1 for v in d["counts"].values()))
        self.assertEqual(d["coverage"],"complete_7d_receipts")
        self.assertEqual(_trade_distribution(rows,truncated=True)["coverage"],
                         "partial_bounded_receipts")

    def test_broker_history_failure_has_no_partial_financial_metrics(self):
        broker=CompleteReadOnlyBroker(self.now)
        broker.product_fills=Mock(side_effect=RuntimeError("unavailable"))
        with self.assertRaises(RuntimeError):
            collect_account_performance(broker,self.root,"BTCUSD",now=self.now)

    def test_wrong_account_scope_is_rejected(self):
        broker=CompleteReadOnlyBroker(self.now)
        with self.assertRaises(ValueError):
            collect_account_performance(broker,self.root,"XAUTUSD",now=self.now)
        broker.allow_orders=True
        with self.assertRaises(ValueError):
            collect_account_performance(broker,self.root,"BTCUSD",now=self.now)

    def test_get_only_performance_endpoint(self):
        class Stub:
            class Perf:
                def snapshot(self):
                    return {"mode":"read_only",
                        "source":"isolated_signed_broker_performance",
                        "accounts":{"BTC":{"status":"loading"},
                                    "GOLD":{"status":"loading"}}}
            pass
        # Bind the explicit stub without involving any real account credentials.
        Stub.isolated_accounts=type("A",(),{"performance":Stub.Perf()})()
        server=ThreadingHTTPServer(("127.0.0.1",0),create_handler(Stub()))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        Thread(target=server.serve_forever,daemon=True).start()
        base="http://127.0.0.1:"+str(server.server_address[1])
        with urlopen(base+"/api/isolated/performance") as response:
            report=json.load(response)
            self.assertEqual(report["mode"],"read_only")
            self.assertEqual(response.headers["Cache-Control"],"no-store")
        with urlopen(base+"/performance.js") as response:
            self.assertIn("last_24h",response.read().decode())
        with self.assertRaises(HTTPError) as blocked:
            urlopen(Request(base+"/api/isolated/performance",
                    data=b"{}",method="POST"))
        self.assertEqual(blocked.exception.code,405)


if __name__=="__main__":
    unittest.main()
