"""Prospective, purged walk-forward research evaluation.

Expiry-only hypothetical observations; no broker access, position sizing,
execution, parameter updates or assertion of a profitable trading strategy.
"""
import argparse, collections, json, math, statistics, tempfile, unittest
import performance as perf
import calibration

MIN_TRAIN=20
MIN_OOS=15
COSTS=(1.,1.5,2.)
ASSETS=("BTC","ETH")

def first_by_recipe(rows):
    chosen={}
    for r in sorted(rows,key=lambda r:(r["observed"],r["id"])):
        key=(r["p"]["asset"],r["expiry"],r["p"]["strategy"])
        chosen.setdefault(key,r)
    return list(chosen.values())

def pnl(r,cost):
    fee=r["p"].get("fee_reserve")
    if not perf.finite(fee) or fee<0:raise ValueError("invalid fee reserve")
    if r["o"] is None:return None
    return r["o"]["hypothetical_expiry_pnl"]-(cost-1)*fee

def mean_r(rows,cost):
    return statistics.mean(pnl(r,cost)/r["p"]["max_loss"] for r in rows) if rows else None

def evaluate_results(rows):
    closed=[r for r in rows if r["o"] is not None]
    out={}
    for cost in COSTS:
        values=[pnl(r,cost) for r in closed]
        loss=-sum(x for x in values if x<0)
        out[str(cost)]=dict(mean_return_on_max_loss=mean_r(closed,cost),
            mean_hypothetical_pnl=statistics.mean(values) if values else None,
            win_rate=sum(x>0 for x in values)/len(values) if values else None,
            profit_factor=sum(x for x in values if x>0)/loss if loss>0 else None)
    return dict(observations=len(rows),settled=len(closed),pending=len(rows)-len(closed),
        distinct_settled_expiry_dates=len({r["expiry"] for r in closed}),cost_sensitivity=out)

def run(rows,min_train=MIN_TRAIN,min_oos=MIN_OOS):
    if type(min_train) is not int or type(min_oos) is not int or min_train<2 or min_oos<2:raise ValueError("invalid sample thresholds")
    for r in rows:pnl(r,1.)
    rows=first_by_recipe(rows)
    by_asset={}
    for asset in ASSETS:
        subset=[r for r in rows if r["p"]["asset"]==asset]
        groups=collections.defaultdict(list)
        for r in subset:groups[r["expiry"]].append(r)
        selected=[];folds=[];skips=collections.Counter()
        counts=collections.Counter()
        for expiry,test in sorted(groups.items()):
            # Use entire observed cohort, including unresolved observations.
            # The earliest observation is a conservative training cut-off.
            cutoff=min(r["observed"] for r in test)
            train=[r for r in subset if r["expiry"]<expiry and r["o"] is not None and r["o"]["reconciled_at"]<cutoff]
            scores={}
            for strategy in perf.STRATEGIES:
                rs=[r for r in train if r["p"]["strategy"]==strategy]
                if len({r["expiry"] for r in rs})>=min_train:
                    scores[strategy]=mean_r(rs,1.5)
            if len(scores)<2:
                skips["insufficient_training_recipes"]+=1;continue
            # Fixed selection rule, not tuned on test results.
            strategy=max(sorted(scores),key=lambda s:scores[s])
            if scores[strategy]<=0:
                skips["no_positive_training_mean"]+=1;continue
            match=[r for r in test if r["p"]["strategy"]==strategy]
            if not match:
                skips["selected_recipe_unavailable"]+=1;continue
            r=match[0];selected.append(r);counts[strategy]+=1
            folds.append(dict(expiry=expiry,training_cutoff=cutoff,selected_strategy=strategy,
                training_recipes=len(scores),training_cost_adjusted_mean_r=scores[strategy],
                settled=r["o"] is not None))
        m=evaluate_results(selected)
        m["status"]="descriptive_oos_only" if m["distinct_settled_expiry_dates"]>=min_oos else "insufficient_oos_evidence"
        by_asset[asset]=dict(**m,selected_recipe_counts=dict(counts),skipped_folds=dict(skips),
            fold_count=len(folds),folds=folds,
            fixed_recipe_baselines={s:evaluate_results([r for r in subset if r["p"]["strategy"]==s]) for s in perf.STRATEGIES})
    return dict(mode="purged_walk_forward_hypothetical",observations=len(rows),by_asset=by_asset,
        minimum_training_dates_per_recipe=min_train,minimum_oos_dates=min_oos,
        selection_cost_multiplier=1.5,execution_enabled=False,actual_profitability_verified=False,
        automatic_updates=False,portfolio_drawdown=None,sharpe=None,
        limitations=["one earliest observation per asset, expiry and recipe",
        "training uses only outcomes reconciled before earliest test observation",
        "fixed recipe baselines include all available dates, not matched holdout",
        "fee multiplier stresses estimated fees only, not slippage or market depth",
        "overlapping expiry horizons are not portfolio trades",
        "no adjustment for repeated research or multiple model comparisons"])

class Tests(unittest.TestCase):
    def rows(self,n=10):
        rs=[]
        for i in range(n):
            expiry=1700000000+i*86400
            for s,value in (("iron_condor",2.),("iron_butterfly",1.)):
                rs.append(dict(id=f"{i}-{s}",observed=expiry-3600,expiry=expiry,
                    p=dict(asset="BTC",strategy=s,max_loss=10.,fee_reserve=.5),
                    o=dict(hypothetical_expiry_pnl=value,reconciled_at=expiry+60)))
        return rs
    def test_insufficient(self):
        self.assertEqual(run(self.rows(2),2,2)["by_asset"]["BTC"]["fold_count"],0)
    def test_chronological(self):
        d=run(self.rows(),2,2)["by_asset"]["BTC"]
        self.assertEqual(d["fold_count"],8)
        self.assertEqual(d["selected_recipe_counts"],{"iron_condor":8})
        self.assertEqual(d["status"],"descriptive_oos_only")
    def test_purge(self):
        rs=self.rows()
        for r in rs:r["o"]["reconciled_at"]=rs[-1]["expiry"]+100
        self.assertEqual(run(rs,2,2)["by_asset"]["BTC"]["fold_count"],0)
    def test_pending(self):
        rs=self.rows();rs[-2]["o"]=None
        d=run(rs,2,2)["by_asset"]["BTC"]
        self.assertEqual((d["pending"],d["settled"]),(1,7))
    def test_cost(self):
        m=evaluate_results(self.rows(1))
        self.assertAlmostEqual(m["cost_sensitivity"]["2.0"]["mean_hypothetical_pnl"],1.)
    def test_duplicates(self):
        rs=self.rows();late=dict(rs[0],id="late",observed=rs[0]["observed"]+1)
        self.assertEqual(len(first_by_recipe(rs+[late])),len(rs))
    def test_no_future_substitute(self):
        rs=self.rows();rs.pop(-2)
        d=run(rs,2,2)["by_asset"]["BTC"]
        self.assertEqual(d["skipped_folds"]["selected_recipe_unavailable"],1)
    def test_bad_fee(self):
        rs=self.rows();rs[0]["p"]["fee_reserve"]=-1
        with self.assertRaises(ValueError):run(rs,2,2)
    def test_no_edge(self):
        rs=self.rows()
        for r in rs:r["o"]["hypothetical_expiry_pnl"]=-1
        self.assertEqual(run(rs,2,2)["by_asset"]["BTC"]["fold_count"],0)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--db");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.db:p.error("journal required")
    doc=run(calibration.load(a.db))
    if a.output:perf.publish(a.output,doc)
    print(json.dumps(dict(mode=doc["mode"],observations=doc["observations"],by_asset={k:{x:v[x] for x in ("status","fold_count","settled","pending","skipped_folds","cost_sensitivity")} for k,v in doc["by_asset"].items()},execution_enabled=False),allow_nan=False))
