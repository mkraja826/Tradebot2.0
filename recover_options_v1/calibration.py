"""Offline probability calibration diagnostics for hypothetical expiry observations.
No strategy updates, account access or orders. Time-purged chronological holdout.
"""
import argparse, collections, json, math, pathlib, sqlite3, statistics, tempfile, unittest, time
import performance as perf

MIN_TRAIN_DATES=30
MIN_TEST_DATES=15
BINS=5
PRIOR_WEIGHT=5.0

def groups(rows):
    out=collections.defaultdict(list)
    for r in rows:out[r["expiry"]].append(r)
    return out

def weights(rows):
    g=groups(rows)
    return [(r,1/len(rs)) for rs in g.values() for r in rs]

def bucket(p):
    if not perf.finite(p) or not 0<=p<=1:raise ValueError("probability")
    return min(BINS-1,int(p*BINS))

def fit(rows,model):
    counts=[0.]*BINS;wins=[0.]*BINS
    for r,w in weights(rows):
        b=bucket(r["p"]["probabilities"][model])
        counts[b]+=w;wins[b]+=w*int(r["o"]["profitable"])
    rates=[(wins[i]+PRIOR_WEIGHT*(i+.5)/BINS)/(counts[i]+PRIOR_WEIGHT) for i in range(BINS)]
    # Weighted pool-adjacent-violators for monotone bin probabilities.
    blocks=[]
    for i,(rate,count) in enumerate(zip(rates,counts)):
        weight=count+PRIOR_WEIGHT
        blocks.append([i,i,rate*weight,weight])
        while len(blocks)>1 and blocks[-2][2]/blocks[-2][3]>blocks[-1][2]/blocks[-1][3]:
            a,b=blocks[-2:];blocks[-2:]=[[a[0],b[1],a[2]+b[2],a[3]+b[3]]]
    calibrated=[0.]*BINS
    for lo,hi,total,weight in blocks:
        for i in range(lo,hi+1):calibrated[i]=total/weight
    return dict(probabilities=calibrated,training_date_weights=counts)

def score(rows,model,mapping=None):
    if not rows:return None
    def p(r):
        x=r["p"]["probabilities"][model]
        return x if mapping is None else mapping["probabilities"][bucket(x)]
    pairs=weights(rows);total=sum(w for r,w in pairs)
    return sum(w*(p(r)-int(r["o"]["profitable"]))**2 for r,w in pairs)/total

def split(rows):
    closed=[r for r in rows if r["o"] is not None]
    dates=sorted(groups(closed))
    if len(dates)<MIN_TRAIN_DATES+MIN_TEST_DATES:return [],[],None
    cut=dates[max(MIN_TRAIN_DATES,len(dates)*2//3)]
    test=[r for r in closed if r["expiry"]>=cut]
    first=min(r["observed"] for r in test)
    # Training outcomes must have been available before ANY test prediction.
    train=[r for r in closed if r["expiry"]<cut and r["o"]["reconciled_at"]<first]
    return train,test,first

def evaluate(rows):
    closed=[r for r in rows if r["o"] is not None]
    train,test,cutoff=split(rows)
    nt,nh=len(groups(train)),len(groups(test))
    result=dict(observations=len(rows),settled=len(closed),settled_expiry_dates=len(groups(closed)),
        training_expiry_dates=nt,holdout_expiry_dates=nh,training_observations=len(train),
        holdout_observations=len(test),first_holdout_observation=cutoff,
        min_training_expiry_dates=MIN_TRAIN_DATES,min_holdout_expiry_dates=MIN_TEST_DATES,
        execution_enabled=False,calibrated=False,automatic_updates=False,models={},
        outcome_type="hypothetical_expiry",actual_profitability_verified=False)
    if nt<MIN_TRAIN_DATES or nh<MIN_TEST_DATES:
        result["status"]="insufficient_chronological_evidence"
        return result
    if len({r["o"]["profitable"] for r in train})<2 or len({r["o"]["profitable"] for r in test})<2:
        result["status"]="insufficient_outcome_diversity";return result
    for model in perf.MODELS:
        mapping=fit(train,model)
        raw=score(test,model);adjusted=score(test,model,mapping)
        result["models"][model]=dict(raw_holdout_brier=raw,calibrated_holdout_brier=adjusted,
            brier_improvement=raw-adjusted,descriptive_improvement=adjusted<raw,
            candidate_mapping=mapping)
    result["status"]="holdout_diagnostics_only"
    return result

def load(path):
    with sqlite3.connect(pathlib.Path(path).resolve().as_uri()+"?mode=ro",uri=True,timeout=5) as c:
        c.execute("PRAGMA query_only=ON")
        raw=c.execute("SELECT id,observed,expiry,payload,outcome FROM observations ORDER BY observed,id LIMIT ?",(perf.MAX_ROWS+1,)).fetchall()
    if len(raw)>perf.MAX_ROWS:raise ValueError("journal bound")
    rows=[perf.validated(r) for r in raw]
    import time
    now=int(time.time())
    if any(r["observed"]>now or (r["o"] is not None and r["o"]["reconciled_at"]>now) for r in rows):raise ValueError("future evidence")
    return rows

class Tests(unittest.TestCase):
    def rows(self,n=90):
        return [dict(observed=1000000+i*86400-3600,expiry=1000000+i*86400,p=dict(asset="BTC",probabilities={k:(.8 if i%2 else .2) for k in perf.MODELS}),o=dict(profitable=bool(i%2),reconciled_at=1000000+i*86400+60)) for i in range(n)]
    def test_empty(self):self.assertEqual(evaluate([])["status"],"insufficient_chronological_evidence")
    def test_split(self):
        a,b,t=split(self.rows());self.assertGreaterEqual(len(groups(a)),30);self.assertGreaterEqual(len(groups(b)),15)
        self.assertTrue(all(r["o"]["reconciled_at"]<t for r in a));self.assertFalse(set(groups(a))&set(groups(b)))
    def test_purge(self):
        rows=self.rows()
        for r in rows[:60]:r["o"]["reconciled_at"]=rows[70]["expiry"]
        self.assertEqual(evaluate(rows)["status"],"insufficient_chronological_evidence")
    def test_monotone(self):
        m=fit(self.rows(),"normal");self.assertEqual(m["probabilities"],sorted(m["probabilities"]))
    def test_score(self):
        self.assertAlmostEqual(score(self.rows(),"normal"),.04)
    def test_cluster_weight(self):
        r=self.rows(2);self.assertAlmostEqual(score(r,"normal"),score(r+[r[0]]*10,"normal"))
    def test_diagnostic(self):
        d=evaluate(self.rows());self.assertEqual(d["status"],"holdout_diagnostics_only");self.assertEqual(len(d["models"]),4);self.assertFalse(d["calibrated"])
    def test_no_diversity(self):
        rows=self.rows()
        for r in rows:r["o"]["profitable"]=True
        self.assertEqual(evaluate(rows)["status"],"insufficient_outcome_diversity")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--db");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.db:p.error("journal required")
    doc=evaluate(load(a.db));doc["generated_at"]=int(time.time())
    if a.output:perf.publish(a.output,doc)
    print(json.dumps(doc,allow_nan=False))
