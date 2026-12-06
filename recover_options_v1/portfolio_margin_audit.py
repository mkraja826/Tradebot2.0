"""Read-only portfolio margin observation validator.
Official reference: https://docs.delta.exchange/#portfoliomargins
No order messages, sizing, setting changes or execution interfaces.
"""
import argparse, decimal, json, math, os, pathlib, tempfile, time, unittest
from decimal import Decimal as D
INDEXES=(".DEXBTUSD",".DEETHUSD")
FIELDS=("positions_upl","risk_margin","margin_floor","im_wo_ucf","im_w_ucf","mm_wo_ucf","mm_w_ucf","commission","blocked_margin","futures_margin_floor","short_options_margin_floor","long_options_margin_floor")
def number(v):
    if type(v) not in (str,int,float):raise ValueError("numeric type")
    try:n=D(str(v))
    except decimal.InvalidOperation:raise ValueError("numeric value")
    if not n.is_finite() or abs(n)>D("1e12"):raise ValueError("numeric bounds")
    return n
def audit(row,account,now):
    if row.get("type")!="portfolio_margins" or str(row.get("user_id"))!=account or not account.endswith("4574"):raise ValueError("identity")
    index=row.get("index_symbol")
    if index not in INDEXES:raise ValueError("index")
    stamp=row.get("timestamp")
    if type(stamp) is not int or not 0<=now-stamp/1e6<=15:raise ValueError("stale observation")
    v={k:number(row[k]) for k in FIELDS if k!="blocked_margin" or k in row}
    missing=[k for k in ("blocked_margin","liquidation_risk") if k not in row]
    for k in ("risk_margin","margin_floor","commission","futures_margin_floor","short_options_margin_floor","long_options_margin_floor"):
        if v[k]<0:raise ValueError("negative unsigned field")
    if type(row.get("under_liquidation")) is not bool or ("liquidation_risk" in row and type(row["liquidation_risk"]) is not bool):raise ValueError("flag type")
    base=max(v["risk_margin"],v["margin_floor"]);u=v["positions_upl"]
    expected=dict(im_wo_ucf=base,im_w_ucf=base-u,mm_wo_ucf=base*D(".8"),mm_w_ucf=base*D(".8")-u,
                  margin_floor=sum(v[k] for k in ("futures_margin_floor","short_options_margin_floor","long_options_margin_floor")))
    # A cent of numerical tolerance is a diagnostic choice, not an exchange rule.
    checks={k:abs(v[k]-x)<=D(".01") for k,x in expected.items()}
    return dict(index=index,observed_at=stamp/1e6,values={k:str(v[k]) if k in v else None for k in FIELDS},
        liquidation_risk=row.get("liquidation_risk"),under_liquidation=row["under_liquidation"],missing_optional_fields=missing,complete_risk_flags=not missing,
        arithmetic_checks=checks,arithmetic_consistent=all(checks.values()),
        execution_enabled=False,actual_multi_leg_margin_verified=False)
def probe():
    import demo_broker as b
    import websocket
    c=b.credentials();account=str(c["account_id"])
    r=b.DemoReadOnly(c).snapshot()
    if not r["account_verified"]:raise ValueError("unverified REST identity")
    # Existing documented demo-only private channel. No proxy or reconnect.
    import ssl
    ws=websocket.create_connection("wss://socket-ind.testnet.deltaex.org",timeout=5,
         http_no_proxy=["socket-ind.testnet.deltaex.org"],redirect_limit=0,
         sslopt={"cert_reqs":ssl.CERT_REQUIRED,"check_hostname":True})
    seen={};authenticated=False;subscribed=False;errors=[]
    try:
        import hmac,hashlib
        t=int(time.time())
        sig=hmac.new(c["api_secret"].encode(),("GET"+str(t)+"/live").encode(),hashlib.sha256).hexdigest()
        ws.send(json.dumps({"type":"key-auth","payload":{"api-key":c["api_key"],"timestamp":t,"signature":sig}}))
        deadline=time.monotonic()+15
        for _ in range(40):
            remaining=deadline-time.monotonic()
            if remaining<=0:break
            ws.settimeout(min(remaining,4))
            try:raw=ws.recv()
            except websocket.WebSocketTimeoutException:continue
            if not isinstance(raw,str) or len(raw)>262144:raise ValueError("message bounds")
            msg=json.loads(raw)
            if msg.get("type")=="key-auth":
                if msg.get("success") is not True or msg.get("status_code")!=200:
                    return dict(authenticated=False,received_indexes=[],status="authentication_failed",
                         execution_enabled=False,margin_mode_verified=False)
                authenticated=True
                ws.send(json.dumps({"type":"subscribe","payload":{"channels":[{"name":"portfolio_margins","symbols":list(INDEXES)}]}}))
            elif msg.get("type")=="subscriptions" and authenticated:
                subscribed=any(isinstance(x,dict) and x.get("name")=="portfolio_margins" for x in msg.get("channels",[]))
            elif msg.get("type")=="portfolio_margins" and authenticated:
                try:
                    a=audit(msg,account,time.time());seen[a["index"]]=a
                except (KeyError,ValueError,TypeError) as e:errors.append(type(e).__name__)
                if len(seen)==2:break
    finally:ws.close()
    return dict(account_suffix="4574",authenticated=authenticated,subscription_acknowledged=subscribed,
        received_indexes=sorted(seen),observations=list(seen.values()),validation_errors=errors,
        status="portfolio_margin_observed" if seen else "no_valid_margin_updates",
        margin_mode_verified=bool(seen),actual_multi_leg_margin_verified=False,
        execution_enabled=False,flat=r["flat"],observed_at=int(time.time()))
class Tests(unittest.TestCase):
    now=1796580000
    def fixture(self):
        return dict(type="portfolio_margins",user_id=1234574,index_symbol=INDEXES[0],timestamp=self.now*1000000,
                    positions_upl="25",risk_margin="100",margin_floor="60",im_wo_ucf="100",im_w_ucf="75",
                    mm_wo_ucf="80",mm_w_ucf="55",commission="2",blocked_margin="77",
                    futures_margin_floor="20",short_options_margin_floor="20",long_options_margin_floor="20",
                    liquidation_risk=False,under_liquidation=False)
    def check(self,r):return audit(r,"1234574",self.now)
    def test_equations(self):self.assertTrue(self.check(self.fixture())["arithmetic_consistent"])
    def test_signed_margin(self):
        r=dict(self.fixture(),positions_upl="120",im_w_ucf="-20",mm_w_ucf="-40")
        self.assertTrue(self.check(r)["arithmetic_consistent"])
    def test_floor_dominates(self):
        r=dict(self.fixture(),risk_margin="50",im_wo_ucf="60",im_w_ucf="35",mm_wo_ucf="48",mm_w_ucf="23")
        self.assertTrue(self.check(r)["arithmetic_consistent"])
    def test_mismatch(self):self.assertFalse(self.check(dict(self.fixture(),im_w_ucf="76"))["arithmetic_consistent"])
    def test_wrong_account(self):
        with self.assertRaises(ValueError):self.check(dict(self.fixture(),user_id=9994574))
    def test_stale(self):
        with self.assertRaises(ValueError):self.check(dict(self.fixture(),timestamp=(self.now-16)*1000000))
    def test_nan(self):
        with self.assertRaises(ValueError):self.check(dict(self.fixture(),risk_margin="NaN"))
    def test_sparse_index_message(self):
        r=self.fixture();del r["blocked_margin"];del r["liquidation_risk"]
        a=self.check(r);self.assertTrue(a["arithmetic_consistent"]);self.assertIsNone(a["liquidation_risk"]);self.assertIsNone(a["values"]["blocked_margin"]);self.assertFalse(a["complete_risk_flags"])
    def test_missing_required(self):
        r=self.fixture();del r["risk_margin"]
        with self.assertRaises(KeyError):self.check(r)
    def test_no_execution(self):self.assertFalse(self.check(self.fixture())["execution_enabled"])
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--check",action="store_true");a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error("read-only diagnostic")
    try:r=probe()
    except Exception as e:r=dict(status="probe_unavailable",error_type=type(e).__name__,margin_mode_verified=False,execution_enabled=False)
    print(json.dumps(r,allow_nan=False))
