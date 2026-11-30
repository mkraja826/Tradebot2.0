import asyncio
import json
import tempfile
import unittest
from datetime import datetime,timezone
from unittest.mock import patch,AsyncMock
from btc_v2_research import qa,context_sources,trade_stream
from btc_v2_research.exit_audit import analyze

class QaTests(unittest.TestCase):
    def test_eviction_and_coverage(self):
        with tempfile.TemporaryDirectory() as root, patch.object(qa,"LIMIT",2):
            self.assertEqual(qa.health(root)["status"],"missing_journal")
            j=qa.Journal(root)
            try:
                for i in range(4):
                    j.write("market",{"status":"complete","n":i})
                self.assertEqual(j.db.execute("SELECT count(*) FROM events").fetchone()[0],2)
                self.assertEqual(qa.health(root)["status"],"degraded")
            finally:
                j.close()
    def test_stop_beyond_liq(self):
        e={"day":"2025-01-02","decision_day":"2025-01-01","opened":{"side":1,"entry":100,"stop":94,"target":110},
           "liquidation_mark":95,"signal":{"execution_eligible":False,"reason":"retest","checks":{}}}
        self.assertEqual(qa.inspect_decision(e)["issues"],["stop_beyond_liquidation"])
    def test_etf_negative_and_missing(self):
        raw="<tr><th>Date</th><th>IBIT</th><th>Total</th></tr><tr><td>11 Jan 2024</td><td>-</td><td>(1.2)</td></tr>"
        row=context_sources.etf(raw,datetime(2024,1,12,tzinfo=timezone.utc))
        self.assertEqual(row["reported_net_usd_millions"],-1.2)
        self.assertEqual(row["incomplete_fund_cells"],1)
    def test_mark_before_trade(self):
        e={"day":"2025-01-02","opened":{"side":1},"closed":{"exit":"stop"},
           "stop":94,"target":110,"liquidation_mark":95}
        def fetch(symbol,start):
            return {start:{"low":95 if symbol.startswith("MARK") else 96,"high":101}}
        self.assertEqual(analyze([json.dumps(e)],fetch)[0]["candidates"],["liquidation"])
    def test_equity_calendar(self):
        self.assertAlmostEqual(context_sources.equity_correlation({1:2,2:3,3:7},{1:4,2:6,3:14},2),1)

class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_reconnect_resets_trade_flow(self):
        try:
            import websockets.asyncio.client as client
        except ImportError:
            self.skipTest("optional locked stream dependency required")
        sessions=[]
        class Socket:
            async def __aenter__(self):
                return self
            async def __aexit__(self,*exc):
                pass
            async def send(self,raw):
                self.frames=iter([{"op":"subscribe","success":True},{"topic":"publicTrade.BTCUSDT",
                    "data":[{"s":"BTCUSDT","S":"Buy","i":"same-id","T":1700000000000,"p":"100","v":"1"}]}])
            async def recv(self):
                try: return json.dumps(next(self.frames))
                except StopIteration: raise ConnectionError()
        def emit(row):
            if row["status"]=="observed":
                sessions.append(row["session_cvd_btc"])
                if len(sessions)==2: raise asyncio.CancelledError
        with patch.object(client,"connect",side_effect=lambda *a,**k: Socket()), patch.object(trade_stream.time,"time",return_value=1700000000), patch.object(asyncio,"sleep",new=AsyncMock()):
            with self.assertRaises(asyncio.CancelledError):
                await trade_stream.run(emit)
        self.assertEqual(sessions,[1,1])
