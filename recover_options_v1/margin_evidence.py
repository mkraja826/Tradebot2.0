"""Read-only account margin diagnostics for Recover Options demo.
No sizing, margin-mode changes, order construction or order submission.
"""
import argparse, json, os, pathlib, tempfile, time, unittest
import demo_broker as b
FIELDS=("balance","available_balance","order_margin","position_margin","portfolio_margin",
        "cross_order_margin","cross_position_margin","blocked_margin")
MARGIN_FIELDS=FIELDS[2:]
INDEXES=(".DEXBTUSD",".DEETHUSD")

def analyze(account,snapshot,wallet,prefs,now):
    if not isinstance(account,str) or not account.endswith("4574") or not snapshot.get("account_verified"):
        raise b.BrokerError("identity not verified")
    if snapshot.get("account_suffix")!="4574" or snapshot.get("environment")!="delta-india-demo":
        raise b.BrokerError("wrong environment")
    if str(prefs.get("user_id"))!=account or not isinstance(wallet,list) or not wallet:
        raise b.BrokerError("account identity mismatch")
    if any(not isinstance(r,dict) or str(r.get("user_id"))!=account for r in wallet):
        raise b.BrokerError("wallet identity mismatch")
    usd=[r for r in wallet if r.get("asset_symbol")=="USD"]
    if len(usd)!=1:raise b.BrokerError("ambiguous USD wallet")
    values={k:str(b.number(usd[0][k])) if usd[0].get(k) is not None else None for k in FIELDS}
    if values["available_balance"] is None or b.number(values["available_balance"])<0:
        raise b.BrokerError("unavailable or invalid balance")
    if b.number(values["available_balance"])!=b.number(snapshot["available_usd"]):
        raise b.BrokerError("wallet changed during capture")
    if any(values[k] is not None and b.number(values[k])<0 for k in MARGIN_FIELDS):
        raise b.BrokerError("negative margin observation")
    age=now-snapshot["observed_at"]
    if not 0<=age<=60:raise b.BrokerError("stale account observation")
    portfolios=prefs.get("enabled_portfolios")
    declared=prefs.get("margin_mode")
    mode=declared if declared in ("isolated","portfolio","cross") else None
    missing=[k for k in FIELDS if values[k] is None]
    return dict(account_suffix="4574",observed_at=now,account_verified=True,
        flat=snapshot["flat"],wallet_usd=values,missing_wallet_fields=missing,
        explicit_margin_mode=mode,margin_mode_verified=mode is not None,
        portfolio_preference_indexes=[k for k in INDEXES if isinstance(portfolios,dict) and k in portfolios],
        auto_topup=prefs.get("default_auto_topup") if type(prefs.get("default_auto_topup")) is bool else None,
        exchange_multi_leg_margin_verified=False,available_balance_is_margin_estimate=False,
        theoretical_expiry_loss_is_margin=False,account_snapshot_atomic=False,
        all_margin_fields_zero=not missing and all(b.number(values[k])==0 for k in MARGIN_FIELDS),
        execution_enabled=False,diagnostic_only=True)

def registry_mode(account,rows):
    # The documented parent-key GET includes the main account itself. Never
    # persist the response: it contains unrelated personal information.
    if not isinstance(rows,list) or len(rows)>100:raise b.BrokerError("registry schema")
    matches=[r for r in rows if isinstance(r,dict) and str(r.get("id"))==account]
    if len(matches)!=1:raise b.BrokerError("main account missing or duplicated")
    r=matches[0]
    if r.get("is_sub_account") is not False:raise b.BrokerError("main account identity not established")
    mode=r.get("margin_mode")
    if mode not in ("isolated","portfolio","cross"):raise b.BrokerError("unknown margin mode")
    index=r.get("pf_index_symbol")
    return dict(explicit_margin_mode=mode,margin_mode_verified=True,
        margin_mode_source="authenticated_GET_sub_accounts_exact_main_id",
        portfolio_margin_enabled=mode=="portfolio",
        main_account_verified=True,pf_index_symbol=index if index in INDEXES else None)


def capture(reader):
    account=str(reader._c["account_id"]);snap=reader.snapshot()
    path="/v2/users/trading_preferences"
    prefs=reader.get(path)["result"]
    wallet=reader.get("/v2/wallet/balances")["result"]
    result=analyze(account,snap,wallet,prefs,int(time.time()))
    try:
        obj=reader.get("/v2/sub_accounts")
        if (obj.get("meta") or {}).get("after"):raise b.BrokerError("registry incomplete")
        registry=registry_mode(account,obj["result"])
        if result["explicit_margin_mode"] is not None and result["explicit_margin_mode"]!=registry["explicit_margin_mode"]:
            raise b.BrokerError("conflicting margin modes")
        result.update(registry)
    except (b.BrokerError,KeyError,TypeError) as exc:
        reason=str(exc) if isinstance(exc,b.BrokerError) and str(exc) in ("main account missing or duplicated","main account identity not established","unknown margin mode","conflicting margin modes","registry incomplete") else "registry read or schema unavailable"
        # A preference hint cannot override missing independent account evidence.
        result.update(margin_mode_verified=False,portfolio_margin_enabled=None,
                      margin_mode_source="unverified",registry_review_required=True,registry_status=reason)
    result["initial_maintenance_liquidation_requirements_verified"]=False
    result["portfolio_configuration_keys"]={k:sorted(v) if isinstance(v,dict) else []
        for k,v in (prefs.get("enabled_portfolios") or {}).items() if k in INDEXES}
    return result

def publish(path,result):
    p=pathlib.Path(path);data=json.dumps(result,sort_keys=True,allow_nan=False).encode()
    if len(data)>8192:raise ValueError("report too large")
    fd,tmp=tempfile.mkstemp(prefix=".margin-",dir=p.parent)
    try:
        with os.fdopen(fd,"wb") as f:f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

class Tests(unittest.TestCase):
    def fixture(self):
        a="1234574";s=dict(account_verified=True,account_suffix="4574",environment="delta-india-demo",flat=True,available_usd="739.33",observed_at=100)
        w=[dict(user_id=a,asset_symbol="USD",**{k:"739.33" if k in ("balance","available_balance") else "0" for k in FIELDS})]
        p=dict(user_id=a,enabled_portfolios={k:{} for k in INDEXES},default_auto_topup=False)
        return a,s,w,p
    def run_case(self,a,s,w,p,now=101):return analyze(a,s,w,p,now)
    def test_flat(self):
        r=self.run_case(*self.fixture())
        self.assertTrue(r["all_margin_fields_zero"]);self.assertFalse(r["exchange_multi_leg_margin_verified"])
    def test_preferences_not_mode(self):
        r=self.run_case(*self.fixture());self.assertEqual(len(r["portfolio_preference_indexes"]),2);self.assertIsNone(r["explicit_margin_mode"])
    def test_mode(self):
        a,s,w,p=self.fixture();p["margin_mode"]="portfolio";self.assertTrue(self.run_case(a,s,w,p)["margin_mode_verified"])
    def test_missing(self):
        a,s,w,p=self.fixture();del w[0]["portfolio_margin"];r=self.run_case(a,s,w,p);self.assertFalse(r["all_margin_fields_zero"]);self.assertIn("portfolio_margin",r["missing_wallet_fields"])
    def test_wrong_account(self):
        a,s,w,p=self.fixture();w[0]["user_id"]="2"
        with self.assertRaises(b.BrokerError):self.run_case(a,s,w,p)
    def test_stale(self):
        with self.assertRaises(b.BrokerError):self.run_case(*self.fixture(),now=161)
    def test_balance_change(self):
        a,s,w,p=self.fixture();w[0]["available_balance"]="1"
        with self.assertRaises(b.BrokerError):self.run_case(a,s,w,p)
    def test_invalid(self):
        a,s,w,p=self.fixture();w[0]["portfolio_margin"]="NaN"
        with self.assertRaises(b.BrokerError):self.run_case(a,s,w,p)
    def test_nonzero(self):
        a,s,w,p=self.fixture();w[0]["portfolio_margin"]="5";self.assertFalse(self.run_case(a,s,w,p)["all_margin_fields_zero"])
    def test_registry_main_mode(self):
        r=registry_mode("1234574",[dict(id=1234574,is_sub_account=False,margin_mode="portfolio",pf_index_symbol=".DEXBTUSD",email="do-not-export")])
        self.assertTrue(r["portfolio_margin_enabled"]);self.assertNotIn("email",r)
    def test_registry_identity(self):
        for rows in ([],[dict(id=9,is_sub_account=False,margin_mode="isolated")],
                     [dict(id=1234574,is_sub_account=True,margin_mode="isolated")],
                     [dict(id=1234574,is_sub_account=False,margin_mode="unknown")]):
            with self.assertRaises(b.BrokerError):registry_mode("1234574",rows)
    def test_registry_duplicate(self):
        r=dict(id=1234574,is_sub_account=False,margin_mode="isolated")
        with self.assertRaises(b.BrokerError):registry_mode("1234574",[r,r])
    def test_publish(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/"latest.json";publish(p,self.run_case(*self.fixture()));self.assertFalse(json.loads(p.read_text())["execution_enabled"])

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");p.add_argument("--output");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only diagnostics only")
    try:
        os.umask(0o077);r=capture(b.DemoReadOnly(b.credentials()))
        if a.output:publish(a.output,r)
        print(json.dumps(r,allow_nan=False))
    except b.BrokerError as e:print(json.dumps({"error":str(e),"execution_enabled":False}));raise SystemExit(1)
    except Exception as e:print(json.dumps({"error":type(e).__name__,"execution_enabled":False}));raise SystemExit(1)
