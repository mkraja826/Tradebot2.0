"""Read-only archived ticker quality audit; not execution/fill verification."""
import argparse, collections, gzip, json, math, pathlib, statistics, unittest
import volatility as vol
import strategies as st

def numeric(x):return type(x) in (int,float) and math.isfinite(x)
def ticker_age(row):
    # Empirical REST timestamp representation. This does not establish the
    # age of individual resting bids or asks or their available sizes.
    t=row.get("exchange_timestamp");r=row.get("received_at")
    if type(t) is not int or not 10**15<=t<10**16 or not numeric(r):return None
    return r-t/1e6

def classify(row):
    age=ticker_age(row)
    if age is None:return "unknown_timestamp"
    if age< -1:return "future_timestamp"
    if age>30:return "old_ticker"
    b,a=row.get("bid"),row.get("ask")
    if not numeric(b) or not numeric(a) or not 0<b<=a:return "invalid_quote"
    spread=(a-b)/((a+b)/2)
    if spread>.2:return "wide_spread"
    return "research_eligible"

def read(path):
    with gzip.open(path,"rb") as f:raw=f.read(16*1024*1024+1)
    if len(raw)>16*1024*1024:raise ValueError("snapshot size")
    rows=json.loads(raw)
    if not isinstance(rows,list) or not 0<len(rows)<=5000:raise ValueError("row count")
    stamp=int(path.name.split(".")[0])
    if any(r.get("received_at")!=stamp for r in rows):raise ValueError("mixed snapshot")
    if len({r["symbol"] for r in rows})!=len(rows):raise ValueError("duplicate symbol")
    return stamp,rows

def summarize(rows,stamp):
    counts=collections.Counter(classify(r) for r in rows)
    ages=[a for r in rows if (a:=ticker_age(r)) is not None]
    good=[r for r in rows if classify(r)=="research_eligible"]
    groups=collections.defaultdict(list)
    for r in good:groups[(r["underlying"],r["expiry_code"])].append(r)
    paired=sum(len({r["strike"] for r in rs if r["option_type"]=="call_options"}&{r["strike"] for r in rs if r["option_type"]=="put_options"}) for rs in groups.values())
    return dict(stamp=stamp,rows=len(rows),quality=dict(counts),median_ticker_age=statistics.median(ages) if ages else None,
        matched_call_put_strikes=paired,research_candidate_count=sum(1 for _ in st.candidates(good,stamp)),
        individual_quote_age_verified=False,depth_verified=False)

def audit(folder,max_files=48):
    if type(max_files) is not int or not 1<=max_files<=168:raise ValueError("file budget")
    paths=sorted(pathlib.Path(folder).glob("*.json.gz"))
    reports=[summarize(rows,stamp) for p in paths[-max_files:] for stamp,rows in [read(p)]]
    counts=collections.Counter()
    for r in reports:counts.update(r["quality"])
    return dict(archive_files=len(paths),audited=len(reports),rows=sum(r["rows"] for r in reports),quality=dict(counts),
                candidate_observations=sum(r["research_candidate_count"] for r in reports),
                paired_strike_observations=sum(r["matched_call_put_strikes"] for r in reports),reports=reports,
                executable_backtest_verified=False,execution_enabled=False)

class Tests(unittest.TestCase):
    def row(self):return dict(received_at=1700000000,exchange_timestamp=1699999998000000,bid=99,ask=101)
    def test_age(self):self.assertEqual(ticker_age(self.row()),2)
    def test_good(self):self.assertEqual(classify(self.row()),"research_eligible")
    def test_stale(self):
        r=self.row();r["exchange_timestamp"]-=40*10**6;self.assertEqual(classify(r),"old_ticker")
    def test_future(self):
        r=self.row();r["exchange_timestamp"]+=4*10**6;self.assertEqual(classify(r),"future_timestamp")
    def test_unknown(self):
        r=self.row();r["exchange_timestamp"]=1700000000;self.assertEqual(classify(r),"unknown_timestamp")
    def test_wide(self):
        r=self.row();r["ask"]=150;self.assertEqual(classify(r),"wide_spread")
    def test_crossed(self):
        r=self.row();r["bid"]=102;self.assertEqual(classify(r),"invalid_quote")
    def test_bounds(self):
        with self.assertRaises(ValueError):audit("/tmp",169)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--archive");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.archive:p.error("archive required")
    print(json.dumps(audit(a.archive),allow_nan=False))
