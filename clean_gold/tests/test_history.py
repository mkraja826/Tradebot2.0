"""End-to-end offline CSV and CLI regression."""
import csv,json,subprocess,sys,unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from clean_gold.history import load_bars

class HistoryTests(unittest.TestCase):
    def write(self,path,rows):
        with path.open("w",newline="") as f:
            w=csv.writer(f);w.writerow(["open_time","open","high","low","close"]);w.writerows(rows)
    def test_sort_and_timezone(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"a.csv"
            self.write(p,[["2026-12-21T15:01:00Z",100,101,99,100],["2026-12-21T20:30:00+05:30",100,101,99,100]])
            b=load_bars(p,"1m")
            self.assertEqual(b[0].open_time.hour,15)
            self.assertEqual(b[0].open_time.minute,0)
    def test_duplicate(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"a.csv";row=["2026-12-21T15:00:00Z",100,101,99,100]
            self.write(p,[row,row])
            with self.assertRaises(ValueError):load_bars(p,"1m")
    def test_invalid_ohlc(self):
        with TemporaryDirectory() as d:
            p=Path(d)/"a.csv";self.write(p,[["2026-12-21T15:00:00Z",100,99,98,100]])
            with self.assertRaises(ValueError):load_bars(p,"1m")
    def test_cli(self):
        with TemporaryDirectory() as d:
            root=Path(d);t=datetime(2026,12,21,15,0,tzinfo=timezone.utc)
            args=[]
            for frame,m in (("15m",15),("1h",60),("4h",240)):
                p=root/(frame+".csv")
                self.write(p,[( (t-timedelta(minutes=m*(60-i))).isoformat(),2000+i,2002+i,1998+i,2000+i) for i in range(60)])
                args.extend(["--"+frame,str(p)])
            p=root/"execution.csv";out=root/"report.json"
            self.write(p,[(t.isoformat(),2060,2061,2059,2060),((t+timedelta(minutes=1)).isoformat(),2062,2082,2061,2080)])
            subprocess.run([sys.executable,"-m","clean_gold.run_backtest","--execution",str(p),*args,
                "--equity","10000","--contract-size","1","--lot-step","1","--min-lots","1","--output",str(out)],check=True,capture_output=True)
            report=json.loads(out.read_text())
            self.assertEqual(report["mode"],"offline")
            self.assertEqual(report["result"]["closed_trades"],1)
            self.assertGreater(report["result"]["net_profit"],0)
