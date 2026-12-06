"""Read-only Delta India demo options snapshots. No account or order APIs."""
import argparse
import json
import math
import re
import sqlite3
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

URL = "https://cdn-ind.testnet.deltaex.org/v2/tickers?contract_types=call_options,put_options"
SYMBOL = re.compile(r"^[CP]-(BTC|ETH)-(\d+(?:\.\d+)?)-(\d{6})$")
MAX_BYTES = 8 * 1024 * 1024
MAX_ROWS = 100_000
MAX_DB_BYTES = 256 * 1024 * 1024

def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None

def fetch():
    request = urllib.request.Request(URL, headers={"Accept":"application/json","User-Agent":"RecoverOptionsV1/1.0"})
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("response exceeds size bound")
    payload = json.loads(raw)
    if payload.get("success") is not True or not isinstance(payload.get("result"), list):
        raise ValueError("invalid exchange response")
    return payload["result"]

def normalize(rows, received):
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = row.get("symbol")
        match = SYMBOL.fullmatch(symbol) if isinstance(symbol, str) else None
        if not match or symbol in seen:
            continue
        seen.add(symbol)
        underlying, strike, expiry = match.groups()
        expected = "call_options" if symbol.startswith("C-") else "put_options"
        if row.get("contract_type") != expected:
            continue
        quotes = row.get("quotes") or {}
        greeks = row.get("greeks") or {}
        if not isinstance(quotes, dict) or not isinstance(greeks, dict):
            continue
        bid, ask = number(quotes.get("best_bid")), number(quotes.get("best_ask"))
        valid_quote = bid is not None and ask is not None and 0 < bid <= ask
        mark = number(row.get("mark_price"))
        spread = (ask-bid)/((ask+bid)/2) if valid_quote else None
        # Preserve exchange volatility and timestamp units; no inferred conversions.
        record = dict(symbol=symbol, underlying=underlying, option_type=expected,
                      strike=float(strike), expiry_code=expiry, received_at=received,
                      exchange_timestamp=row.get("timestamp"), bid=bid, ask=ask,
                      relative_spread=spread, mark=mark, spot=number(row.get("spot_price")),
                      mark_vol_raw=number(row.get("mark_vol")), oi=number(row.get("oi")),
                      volume=number(row.get("volume")), delta=number(greeks.get("delta")),
                      gamma=number(greeks.get("gamma")), theta=number(greeks.get("theta")),
                      vega=number(greeks.get("vega")), rho=number(greeks.get("rho")),
                      contract_value=number(row.get("contract_value")),
                      trading_status=row.get("product_trading_status"),
                      valid_quote=bool(valid_quote))
        result.append(record)
    if not result:
        raise ValueError("no valid BTC/ETH options")
    if len(result) > 5000:
        raise ValueError("unexpected option universe size")
    return result

def store(path, rows):
    if len(rows) > MAX_ROWS:
        raise ValueError("snapshot too large")
    # A dedicated SQLite database only; no integration with existing trading DBs.
    with sqlite3.connect(path, timeout=5) as db:
        page_size = db.execute("PRAGMA page_size").fetchone()[0]
        db.execute("PRAGMA max_page_count = %d" % (MAX_DB_BYTES // page_size))
        db.execute("CREATE TABLE IF NOT EXISTS option_snapshots (id INTEGER PRIMARY KEY, received_at INTEGER NOT NULL, symbol TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(received_at,symbol))")
        db.execute("CREATE INDEX IF NOT EXISTS options_by_symbol_time ON option_snapshots(symbol,received_at)")
        db.executemany("INSERT OR IGNORE INTO option_snapshots(received_at,symbol,payload) VALUES(?,?,?)",
                       [(r["received_at"],r["symbol"],json.dumps(r,allow_nan=False,separators=(",",":"))) for r in rows])
        db.execute("DELETE FROM option_snapshots WHERE received_at < ?", (int(time.time())-7*86400,))
        db.execute("DELETE FROM option_snapshots WHERE id IN (SELECT id FROM option_snapshots ORDER BY received_at DESC,id DESC LIMIT -1 OFFSET ?)",(MAX_ROWS,))

def summarize(rows):
    return {"contracts":len(rows),"btc":sum(r["underlying"]=="BTC" for r in rows),
            "eth":sum(r["underlying"]=="ETH" for r in rows),
            "valid_two_sided_quotes":sum(r["valid_quote"] for r in rows),
            "delta_present":sum(r["delta"] is not None for r in rows),
            "mark_vol_present":sum(r["mark_vol_raw"] is not None for r in rows),
            "received_at":rows[0]["received_at"],
            "exchange_freshness_verified":False,"execution_enabled":False}

class Tests(unittest.TestCase):
    def fixture(self):
        return {"symbol":"C-BTC-60000-061226","contract_type":"call_options",
                "quotes":{"best_bid":"10","best_ask":"12"},"greeks":{"delta":"0.4"},
                "mark_price":"11","mark_vol":"0.5"}
    def test_quote(self):
        row=normalize([self.fixture()],int(time.time()))[0]
        self.assertTrue(row["valid_quote"])
        self.assertAlmostEqual(row["relative_spread"],2/11)
    def test_crossed(self):
        r=self.fixture(); r["quotes"]["best_bid"]="13"
        self.assertFalse(normalize([r],int(time.time()))[0]["valid_quote"])
    def test_dedup(self):
        r=self.fixture()
        self.assertEqual(len(normalize([r,r],int(time.time()))),1)
    def test_bad_number(self):
        self.assertIsNone(number("NaN"))
        self.assertIsNone(number("inf"))
    def test_unsupported_asset(self):
        r=self.fixture(); r["symbol"]="C-XAUT-60000-061226"
        with self.assertRaises(ValueError): normalize([r],int(time.time()))
    def test_storage(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"options.sqlite"
            rows=normalize([self.fixture()],int(time.time()))
            store(path,rows);store(path,rows)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM option_snapshots").fetchone()[0],1)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--database",type=Path,help="Optional dedicated SQLite database; omit for stateless scan")
    args=p.parse_args()
    if args.self_test:
        suite=unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
    rows=normalize(fetch(),int(time.time()))
    if args.database:
        store(args.database,rows)
    print(json.dumps(summarize(rows),sort_keys=True))

if __name__=="__main__":
    main()
