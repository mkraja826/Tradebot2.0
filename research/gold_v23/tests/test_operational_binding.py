"""Offline read-only broker contract and operational binding acceptance."""
import unittest,tempfile,sqlite3,json,sys,threading
from pathlib import Path
from contextlib import closing
from dataclasses import replace,asdict
from datetime import datetime,timezone
from types import ModuleType
from unittest.mock import patch
from http.server import HTTPServer
from http.client import HTTPConnection
from research.gold_v23 import broker_observation as bo,operational_preview as op,operational_projection as proj
from research.gold_v23 import release_runtime as rr,release_candidate as rc,demo_execution as de,loss_recovery as lr
from research.gold_v23.arbitration import Candidate,FAMILIES
from research.gold_v23.market_features import Economics
from research.gold_v23.risk_allocation import RiskPolicy
from research.gold_v23.strategy_control import Registry
from test_independent_strategy_matrix import scenarios
from test_integration import Adapter
from test_historical_backtest import bar
from test_strategy_control import ExistingAPI,Base

ROOT=Path(__file__).resolve().parents[3]
def iso(t):return datetime.fromtimestamp(t,timezone.utc).isoformat()
class DeltaDemo:
    """Only the audited read methods; any unexpected method fails."""
    def __init__(self,now):
        self.now=now;self.calls=[];self.account=12345;self.rows=[];self.orders=[];self.fills=[];self.receipts={}
        self.mark=100.;self.bid=99.9;self.ask=100.;self.cursor=None
    def wallet(self):
        self.calls.append("wallet");return {"result":[{"asset_symbol":"USD","user_id":self.account,"available_balance":"900"}],"meta":{"net_equity":"1000"}}
    def product(self,symbol):
        self.calls.append("product");return dict(symbol=symbol,id=777,contract_unit_currency="XAUT",
            settling_asset={"symbol":"USD"},quoting_asset={"symbol":"USD"},notional_type="vanilla",tick_size=".01",contract_value=".001")
    def positions(self,pid):self.calls.append("positions");return self.rows
    def active_orders_page(self,pid,after=None):
        self.calls.append("orders");return dict(result=self.orders,meta={"after":self.cursor})
    def fills_page(self,pid,after=None,*,start_time_us=None):
        self.calls.append("fills");return dict(result=self.fills,meta={})
    def ticker(self,symbol):
        self.calls.append("ticker");return dict(symbol=symbol,product_id=777,timestamp=self.now*1000000,mark_price=self.mark,
            quotes=dict(best_bid=self.bid,best_ask=self.ask))
    def order(self,cid):self.calls.append("order");return self.receipts[cid]
    def _request(self,method,path,*,auth):
        if method!="GET" or auth is not True or not path.startswith("/v2/orders/"):raise AssertionError("mutation")
        self.calls.append("numeric_order");return self.receipts[int(path.rsplit("/",1)[1])]

class BindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"v23-ops-test";self.root.mkdir()
        self.scope=de.Scope("12345",777)
        pkg=ModuleType("recover_trading");mod=ModuleType("recover_trading.broker")
        mod.DeltaDemo=DeltaDemo;mod.DEMO_API=bo.DEMO_ENDPOINT
        p=patch.dict(sys.modules,{"recover_trading":pkg,"recover_trading.broker":mod});p.start();self.addCleanup(p.stop)
        self.now=216005;self.b=DeltaDemo(self.now)
        self.collector=bo.Collector(self.b,self.scope,clock=lambda:self.b.now)
        self.j=de.Journal(self.root/"v23-execution-fixture.sqlite",self.scope)
        data=rr.load_config(ROOT/rc.ROOT/"release_config.example.json")
        self.config=replace(rr.config_value(data),history_bars=64)
        self.registry=Registry(self.root/"settings.sqlite",account=self.scope.account_id,environment=self.scope.environment,symbol=self.scope.symbol)
        self.registry.initialize(initial_modes={k:"enabled" for k in FAMILIES})
        c=next(scenarios());self.c=replace(c,features=replace(c.features,boundary=self.now//300*300,as_of=self.now))
    def archive(self,missing=False):
        p=self.root/"archive.sqlite"
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("CREATE TABLE samples(symbol,series,stamp,payload)")
            boundary=self.now//300*300
            for t in range(boundary-64*300,boundary,300):
                if missing and t==boundary-300:continue
                d=asdict(bar(t,100));d.pop("prints");d["time"]=d.pop("start")
                db.execute("INSERT INTO samples VALUES(?,?,?,?)",("XAUTUSD","candle:5m",t,json.dumps(d)))
        return p
    def collector_flat(self):
        o=self.collector.collect(leverage=20);self.assertIsNotNone(o.snapshot,o.warnings);self.assertTrue(o.snapshot.flat());return o.snapshot
    def prepare(self):
        snap=self.collector_flat();c=self.c;f=c.features
        r=self.j.entry(f,Economics(.01,.001,10,10000,.3,0,0),(Candidate(c.module.FAMILY,f.boundary,c.setup),),snap,RiskPolicy(.01,.2),lr.Memory(),
            modes={k:"enabled" for k in FAMILIES},now=self.now)
        self.assertEqual(r["status"],"prepared",r)
        # This callback is an in-memory acknowledgment, never a broker method.
        x=self.j.dispatch(r["command_id"],lambda req:{"id":333},enabled=True,snapshot=snap,now=self.now,modes={k:"enabled" for k in FAMILIES})
        self.assertEqual(x["status"],"acknowledged")
        with closing(self.j.connect(True)) as db:o=self.j.state(db)["owner"]
        p=o["plan"];cid=o["entry_id"];q=p.contracts
        self.b.receipts[cid]=dict(id=333,client_order_id=cid,product_id=777,side="buy",reduce_only=False,
            state="closed",size=q,unfilled_size=0,average_fill_price=str(p.entry),
            bracket_stop_loss_price=str(p.stop),bracket_take_profit_price=str(p.target))
        self.b.fills=[self.fill("entry",333,"buy",q,p.entry,.10,self.now+1,q)]
        self.b.rows=[dict(product_id=777,size=q,entry_price=str(p.entry),created_at=iso(self.now+1),margin_mode="isolated")]
        self.b.orders=[self.leg(111,"stop_loss_order",q,p.stop),self.leg(222,"take_profit_order",q,p.target)]
        self.b.now+=2
        return cid,p,q
    def fill(self,fid,oid,side,q,price,fee,t,newsize):
        return dict(id=fid,order_id=oid,product_id=777,side=side,size=q,price=str(price),commission=str(fee),
            settling_asset_symbol="USD",created_at=iso(t),meta_data={"new_position":{"size":newsize}})
    def leg(self,oid,kind,q,px):
        return dict(id=oid,product_id=777,side="sell",reduce_only=True,state="pending",size=q,unfilled_size=q,
            stop_order_type=kind,stop_trigger_method="mark_price",stop_price=str(px))
    def runtime(self,path,adapter=None):
        return op.Runtime(self.root,self.j,self.collector,self.registry,self.config,path,clock=lambda:self.b.now,adapter=adapter)
    def test_compact_open_requires_matching_margined_evidence(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        row=dict(self.b.rows[0],user_id=self.b.account,product_symbol="XAUTUSD")
        self.b.rows=dict(size=q,entry_price=str(p.entry))
        with patch.object(self.b,"margined_positions",create=True,return_value=[row]) as details:
            obs=self.collector.collect(seed=seed,leverage=20)
            self.assertIsNotNone(obs.snapshot,obs.warnings)
            self.assertTrue(obs.snapshot.protected())
            self.assertEqual(details.call_count,2)
            self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
            op.capture_protective_ids(self.j,obs.snapshot)
            self.assertEqual(op.owned_seed(self.j)[0].protective_ids,(111,222))
            self.assertFalse(bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now).flat())
            for bad in ([],[row,row],*[ [dict(row,**change)] for change in
                    (dict(user_id=9),dict(product_id=9),dict(product_symbol="other"),dict(size=-q),
                     dict(entry_price="1"),dict(margin_mode="cross"),dict(created_at=None)) ]):
                details.return_value=bad
                self.assertIsNone(self.collector.collect(seed=seed,leverage=20).snapshot)
            details.side_effect=[[row],[]]
            self.assertIsNone(self.collector.collect(seed=seed,leverage=20).snapshot)
        self.b.rows=dict(size=0,entry_price=None)
        self.b.orders=[]
        self.b.now+=2
        current=bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)
        self.assertEqual(self.j.recognize_flat_closure(current,expected_entry_id=cid,now=self.b.now)["status"],
                         "flat_attribution_unverified")
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now)),1)

    def test_defer_missing_exit_requires_terminal_receipt_and_stable_flatness(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.receipts[cid].update(user_id=self.b.account,product_symbol=self.scope.symbol)
        # Authenticated exit exists but has no verified protective parent metadata.
        self.b.receipts[999]=dict(id=999,product_id=777,user_id=self.b.account,product_symbol=self.scope.symbol,
            side="sell",reduce_only=True,state="closed",size=q,unfilled_size=0)
        self.b.fills.append(self.fill("exit",999,"sell",q,p.stop,.2,self.now+2,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=1
        def collect():
            return self.collector.collect(seed=seed,leverage=20,defer_exit_history=True)
        with patch.object(self.b,"positions",side_effect=[[],[dict(product_id=777,size=q)]]):
            self.assertIsNone(collect().snapshot)
        with patch.object(self.b,"active_orders_page",side_effect=[dict(result=[],meta={}),dict(result=[dict(product_id=777,id=1)],meta={})]):
            self.assertIsNone(collect().snapshot)
        self.b.receipts[cid]["state"]="pending"
        self.assertIsNone(collect().snapshot)
        self.assertTrue(self.j.report()["pending"])
        self.b.receipts[cid]["state"]="closed"
        obs=collect()
        self.assertIsNotNone(obs.snapshot,obs.warnings)
        self.assertTrue(obs.snapshot.flat())
        self.assertFalse(obs.fill_chain_complete)
        self.assertIsNone(obs.close)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"flat_attribution_unverified")
        self.assertIsNone(self.j.report()["owner"])
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now)),1)

    def test_repeated_flatness_verification_without_history(self):
        with patch.object(self.b,"positions",wraps=self.b.positions) as pos, patch.object(self.b,"active_orders_page",wraps=self.b.active_orders_page) as orders, patch.object(self.b,"fills_page",side_effect=AssertionError("history forbidden")), patch.object(self.b,"order",side_effect=AssertionError("history forbidden")):
            result=bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)
            self.assertTrue(result.flat())
            self.assertEqual(pos.call_count,2)
            self.assertEqual(orders.call_count,2)

    def test_repeated_flatness_detects_position_change(self):
        with patch.object(self.b,"positions",side_effect=[[],[dict(product_id=777,size=-5,margin_mode="isolated")]]):
            with self.assertRaisesRegex(ValueError,"position_changed_during_read"):
                bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)

    def test_repeated_flatness_detects_order_change(self):
        with patch.object(self.b,"active_orders_page",side_effect=[dict(result=[],meta={}),dict(result=[dict(id=111,product_id=777)],meta={})]):
            with self.assertRaisesRegex(ValueError,"orders_changed_during_read"):
                bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)

    def test_repeated_flatness_detects_account_change(self):
        good=self.b.wallet()
        bad={"result":[dict(asset_symbol="USD",user_id=999)]}
        with patch.object(self.b,"wallet",side_effect=[good,bad]):
            with self.assertRaisesRegex(ValueError,"wrong_account"):
                bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)

    def test_repeated_flatness_nonflat_not_ready(self):
        self.b.orders=[dict(id=111,product_id=777)]
        self.assertFalse(bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now).flat())

    def test_repeated_flatness_does_not_clear_pending_submission(self):
        cid,p,q=self.prepare()
        self.b.rows=[];self.b.orders=[]
        self.assertTrue(bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now).flat())
        self.assertTrue(self.j.report()["pending"])
        self.assertIsNotNone(self.j.report()["owner"])

    def test_independent_exposure_reader(self):
        with patch.object(self.b,"fills_page",side_effect=AssertionError("history forbidden")), patch.object(self.b,"order",side_effect=AssertionError("history forbidden")):
            exposure=bo.read_current_exposure(self.b,self.scope,clock=lambda:self.b.now)
            self.assertTrue(exposure.flat())
            self.b.rows=[dict(product_id=777,size=-5,margin_mode="isolated")]
            exposure=bo.read_current_exposure(self.b,self.scope,clock=lambda:self.b.now)
            self.assertEqual(exposure.signed_size,-5)
            self.assertFalse(exposure.flat())
            self.b.rows=[]
            self.b.orders=[dict(id=111,product_id=777)]
            self.assertFalse(bo.read_current_exposure(self.b,self.scope,clock=lambda:self.b.now).flat())

    def test_independent_exposure_wrong_scope(self):
        self.b.account=999
        with self.assertRaisesRegex(ValueError,"wrong_account"):
            bo.read_current_exposure(self.b,self.scope,clock=lambda:self.b.now)

    def test_independent_exposure_incomplete_orders(self):
        self.b.cursor="repeat"
        with self.assertRaisesRegex(ValueError,"invalid_cursor"):
            bo.read_current_exposure(self.b,self.scope,clock=lambda:self.b.now)

    def test_flat_read_only_scope_and_missing_leverage(self):
        self.collector_flat()
        self.assertIsNone(self.collector.collect().snapshot)
        self.b.account=999
        self.assertIsNone(self.collector.collect(leverage=20).snapshot)
        self.assertNotIn("submit",self.b.calls)
    def test_product_scoped_flat_sentinel(self):
        for price in (None,0,"0"):
            self.b.rows={"size":0,"entry_price":price}
            self.collector_flat()
    def test_unscoped_nonflat_and_malformed_flat_rejected(self):
        for rows in ({"size":2,"entry_price":100},
                     {"size":0,"entry_price":100},
                     {"size":0,"entry_price":0,"unexpected":1},
                     {"size":False,"entry_price":0},
                     [{"size":0,"entry_price":0}],
                     {"size":0,"entry_price":0,"product_id":999}):
            self.b.rows=rows
            self.assertIsNone(self.collector.collect(leverage=20).snapshot,rows)
    def test_flat_sentinel_to_empty_list_consistent(self):
        with patch.object(self.b,"positions",side_effect=[{"size":0,"entry_price":0},[]]):
            self.collector_flat()
    def test_flat_sentinel_to_nonflat_rejected(self):
        with patch.object(self.b,"positions",side_effect=[{"size":0,"entry_price":0},
                [{"product_id":777,"size":1,"entry_price":"100","margin_mode":"isolated"}]]):
            self.assertIsNone(self.collector.collect(leverage=20).snapshot)
    def test_unowned_and_incomplete_orders(self):
        self.b.rows=[dict(product_id=777,size=2,entry_price=100,margin_mode="isolated")]
        self.assertIsNone(self.collector.collect(leverage=20).snapshot)
        self.b.rows=[];self.b.cursor="repeated"
        self.assertIsNone(self.collector.collect(leverage=20).snapshot)
    def test_flat_preview_no_commands_and_source_unchanged(self):
        path=self.archive();before=path.read_bytes()
        r=self.runtime(path,Adapter(self.c)).cycle(leverage=20)
        self.assertEqual(r["lifecycle"],"flat_observed")
        self.assertEqual(r["preview"]["observations"],64)
        self.assertEqual(r["preview"]["status"],"allocated",r)
        self.assertEqual(r["preview"]["selected"]["family"],self.c.module.FAMILY)
        self.assertFalse(self.j.report()["commands"])
        self.assertEqual(before,path.read_bytes())
    def test_gap_preview_warning(self):
        r=self.runtime(self.archive(True),Adapter(self.c)).cycle(leverage=20)
        self.assertEqual(r["preview"]["status"],"preview_unavailable")
        self.assertTrue(r["warnings"])
        self.assertFalse(self.j.report()["commands"])
    def test_lock_excludes_second_worker_and_releases(self):
        with op.local_lease(self.root,self.scope):
            with self.assertRaises(BlockingIOError):
                with op.local_lease(self.root,self.scope):pass
        with op.local_lease(self.root,self.scope):pass
    def test_entry_replay_and_reopen(self):
        cid,p,q=self.prepare();seed,pending=op.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertTrue(obs.fill_chain_complete,obs.warnings)
        self.assertTrue(obs.snapshot.protected())
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
        self.j=de.Journal(self.j.path,self.scope)
        with closing(self.j.connect(True)) as db:self.assertEqual(self.j.state(db)["owner"]["plan"].family,p.family)
    def test_missing_history_verified_flat(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(
            self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],
            "owned_open"
        )
        self.b.rows=[]
        self.b.orders=[]
        self.b.now+=1
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNotNone(obs.snapshot,obs.warnings)
        self.assertTrue(obs.snapshot.flat())
        self.assertFalse(obs.fill_chain_complete)
        self.assertIsNone(obs.close)
        r=self.j.observe(obs.snapshot,obs.entry,now=self.b.now)
        self.assertEqual(r["status"],"flat_attribution_unverified")
        self.assertIsNone(self.j.report()["closed"][0]["net_usd"])
        self.assertFalse(self.j.recovery_memory().reviews)
        self.assertIsNone(self.j.report()["owner"])
        self.assertEqual(self.j.observe(obs.snapshot,now=self.b.now)["status"],"flat_observed")

    def test_missing_history_open_position_retains_protection(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNone(obs.snapshot)

    def test_missing_history_unresolved_entry_not_cleared(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[]
        self.b.orders=[]
        self.b.now+=1
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNotNone(obs.snapshot)
        r=self.j.observe(obs.snapshot,obs.entry,now=self.b.now)
        self.assertEqual(r["status"],"entry_outcome_unconfirmed")
        self.assertIsNotNone(self.j.report()["owner"])
        self.assertTrue(self.j.report()["pending"])

    def test_missing_history_active_orders_rejected(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[]
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNone(obs.snapshot)

    def test_missing_history_exposure_race_rejected(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        live=self.b.rows
        self.b.orders=[]
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            with patch.object(self.b,"positions",side_effect=[[],live]):
                obs=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNone(obs.snapshot)

    def test_wrong_fill_chain_and_unknown_protective_id(self):
        cid,p,q=self.prepare();seed,_=op.owned_seed(self.j)
        self.b.fills[0]["meta_data"]["new_position"]["size"]=q+1
        self.assertIsNone(self.collector.collect(seed=seed,leverage=20).snapshot)
        self.b.fills[0]["meta_data"]["new_position"]["size"]=q
        self.b.fills.append(self.fill("exit",999,"sell",q,p.entry-1,.2,self.now+2,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=1
        self.assertIsNone(self.collector.collect(seed=seed,leverage=20).snapshot)
    def test_recovered_historical_protective_exit(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)

        entry=self.b.receipts[cid]
        entry["created_at"]=iso(seed.anchor+0.1)

        self.b.receipts[999]=dict(
            id=999,
            user_id=12345,
            product_id=777,
            product_symbol="XAUTUSD",
            side="sell",
            reduce_only=True,
            state="closed",
            size=q,
            unfilled_size=0,
            bracket_order=True,
            stop_order_type="stop_loss_order",
            stop_trigger_method="mark_price",
            margin_mode="isolated",
            stop_price=str(p.stop),
            created_at=iso(seed.anchor+0.2),
            meta_data={
                "parent_type":"position",
                "parent_id":"12345_XAUTUSD",
                "entry_price":str(p.entry)
            }
        )

        self.b.fills.append(
            self.fill("exit",999,"sell",q,p.stop,
                      .2,self.b.now+228,0)
        )

        self.b.rows=[]
        self.b.orders=[]
        self.b.now+=230

        obs=self.collector.collect(seed=seed,leverage=20)

        self.assertIsNotNone(obs.snapshot,obs.warnings)
        self.assertTrue(obs.snapshot.flat())
        self.assertTrue(obs.fill_chain_complete)
        self.assertTrue(obs.entry.terminal)
        self.assertEqual(obs.entry.filled,q)
        self.assertIsNone(obs.close)

        funding=bo.FundingEvidence(self.scope,cid,.01,self.b.now,True,"fixture settlement")
        classified=self.collector.collect(seed=seed,leverage=20,funding_paid=funding)
        self.assertEqual(classified.close.reason,"stop_loss")
        self.assertAlmostEqual(classified.entry.first_fill_at,seed.anchor+1)
        self.assertAlmostEqual(classified.close.last_fill_at,self.b.now-2)
        self.b.receipts[999]["stop_order_type"]="take_profit_order"
        self.b.receipts[999]["stop_price"]=str(p.target)
        tp=self.collector.collect(seed=seed,leverage=20,funding_paid=funding)
        self.assertEqual(tp.close.reason,"take_profit")
        self.b.receipts[999]["stop_order_type"]="stop_loss_order"
        self.b.receipts[999]["stop_price"]=str(p.stop)

        # Wrong account must not be accepted.
        self.b.receipts[999]["user_id"]=99999
        bad=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNone(bad.snapshot)

        self.b.receipts[999]["user_id"]=12345

        # Wrong stop price must not be accepted.
        self.b.receipts[999]["stop_price"]=str(p.stop+10)
        bad=self.collector.collect(seed=seed,leverage=20)
        self.assertIsNone(bad.snapshot)

        self.b.receipts[999]["stop_price"]=str(p.stop)

        r=self.j.observe(
            obs.snapshot,obs.entry,obs.close,
            now=self.b.now
        )

        self.assertEqual(
            r["status"],"flat_attribution_unverified"
        )
        self.assertIsNone(self.j.report()["owner"])
        self.assertFalse(self.j.report()["pending"])

    def test_delayed_protective_history_retains_terminal_receipt(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[];self.b.orders=[]
        self.b.fills.append(self.fill("exit",999,"sell",q,p.stop,.2,self.b.now+1,0))
        self.b.now+=2
        entry=self.b.receipts[cid]
        def lookup(b,scope,**kw):
            if kw.get("client_id")==cid:return entry
            raise ValueError("historical_order_unresolved")
        with patch.object(bo,"lookup_order",side_effect=lookup):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertTrue(obs.snapshot.flat())
        self.assertTrue(obs.entry.terminal)
        self.assertFalse(obs.fill_chain_complete)
        self.assertIsNone(obs.close)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],
                         "flat_attribution_unverified")
        self.assertIsNone(self.j.report()["owner"])

    def test_accounting_backlog_survives_restart_and_does_not_own_exposure(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        self.b.fills.append(self.fill("exit",999,"sell",q,p.stop,.2,self.b.now-1,0))
        entry=self.b.receipts[cid]
        def lookup(b,scope,**kw):
            if kw.get("client_id")==cid:return entry
            raise ValueError("historical_order_unresolved")
        with patch.object(bo,"lookup_order",side_effect=lookup):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],
                         "flat_attribution_unverified")
        self.j=de.Journal(self.j.path,self.scope)
        pending=self.j.accounting_pending(now=self.b.now)
        self.assertEqual(len(pending),1)
        self.assertEqual(pending[0][0],cid)
        self.assertEqual(pending[0][1]["filled"],q)
        self.assertEqual(pending[0][1]["entry_order_id"],333)
        self.assertIsNone(self.j.report()["closed"][0]["net_usd"])
        self.assertIsNone(self.j.report()["owner"])
        self.assertFalse(self.j.report()["pending"])
        self.assertEqual(self.j.observe(obs.snapshot,now=self.b.now)["status"],"flat_observed")
        self.assertTrue(self.j.accounting_retry(cid,now=self.b.now))
        self.assertFalse(self.j.accounting_retry(cid,now=self.b.now))
        self.assertEqual(self.j.accounting_pending(now=self.b.now),())
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now+60)),1)

    def test_idempotent_accounting_enrichment_restart(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        self.b.fills.append(self.fill("exit",999,"sell",q,p.stop,.2,self.b.now-1,0))
        entry=self.b.receipts[cid]
        def lookup(b,scope,**kw):
            if kw.get("client_id")==cid:return entry
            raise ValueError("historical_order_unresolved")
        with patch.object(bo,"lookup_order",side_effect=lookup):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],
                         "flat_attribution_unverified")
        recovery=dict(receipt=obs.entry,signed_size=0,exited=q,average_exit=p.stop,
                      exit_fee=.2,last_fill=self.b.now-1,fill_ids=("entry","exit"),order_ids=(333,999))
        now=self.b.now
        from contextlib import closing
        from research.gold_v23 import shadow_trading as sh
        with closing(self.j.connect()) as db,db:
            db.execute("INSERT INTO closed VALUES(?,?)",("foreign-fixture",sh.dumps(dict(entry_id="foreign-fixture",accounting_enrichment=dict(fill_ids=("exit",),order_ids=(888,))))))
        self.assertEqual(self.j.accounting_enrich(cid,recovery,now=now)["status"],
                         "accounting_cross_trade_conflict")
        with closing(self.j.connect()) as db,db:
            db.execute("DELETE FROM closed WHERE entry_id=?",("foreign-fixture",))
        self.assertEqual(self.j.accounting_enrich(cid,recovery,now=now)["status"],
                         "accounting_funding_pending")
        self.j=de.Journal(self.j.path,self.scope)
        row=self.j.report()["closed"][0]
        self.assertIsNone(row["net_usd"])
        self.assertEqual(row["exit_fees"],.2)
        self.assertFalse(self.j.recovery_memory().reviews)
        self.assertEqual(len(self.j.accounting_pending(now=now)),1)
        self.assertEqual(self.j.accounting_enrich(cid,recovery,now=now)["status"],
                         "accounting_already_recorded")
        self.assertEqual(self.j.report()["closed"][0],row)
        self.assertEqual(self.j.accounting_enrich(cid,dict(recovery,average_exit=p.stop+1),now=now)["status"],
                         "accounting_conflict")
        self.assertEqual(self.j.report()["closed"][0],row)
        funding=bo.FundingEvidence(self.scope,cid,0.,now,True,"fixture")
        self.assertEqual(self.j.accounting_enrich(cid,recovery,funding=funding,now=now)["status"],
                         "accounting_resolved")
        self.j=de.Journal(self.j.path,self.scope)
        row=self.j.report()["closed"][0]
        self.assertIsNotNone(row["net_usd"])
        self.assertEqual(row["accounting_backlog"]["status"],"resolved")
        self.assertEqual(self.j.accounting_pending(now=now+3600),())
        self.assertEqual(self.j.accounting_enrich(cid,recovery,funding=funding,now=now)["status"],
                         "accounting_already_recorded")
        self.assertEqual(self.j.accounting_enrich(cid,recovery,now=now)["status"],
                         "accounting_already_recorded")
        self.assertEqual(self.j.accounting_enrich(cid,recovery,funding=replace(funding,paid_usd=1),now=now)["status"],
                         "accounting_conflict")
        self.assertEqual(self.j.report()["closed"],[row])
        self.assertIsNone(self.j.report()["owner"])
        self.assertFalse(self.j.report()["pending"])
        # M10: a fully verified reconstruction is learnable exactly once.
        reviews=self.j.recovery_memory().reviews
        self.assertEqual(len(reviews),1)
        self.assertEqual(reviews[0].trade_id,cid)
        self.assertAlmostEqual(reviews[0].net_usd,row["net_usd"])
        from research.gold_v23.operational_learning import sync
        path=self.j.path.with_name("v23-learning-recovery.sqlite")
        self.assertEqual(sync(self.j,path)["recorded"],1)
        self.assertEqual(sync(de.Journal(self.j.path,self.scope),path)["recorded"],0)
        report=proj.report(self.j,start=0,end=now+1,as_of=now)
        self.assertEqual(len(report["trades"]),1)
        self.assertEqual(report["accounting_pending"],0)

    def test_delayed_history_without_terminal_entry_stays_pending(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        with patch.object(bo,"lookup_order",side_effect=ValueError("historical_order_unresolved")):
            obs=self.collector.collect(seed=seed,leverage=20)
        self.assertTrue(obs.snapshot.flat())
        self.assertIsNone(obs.entry)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],
                         "entry_outcome_unconfirmed")
        self.assertTrue(self.j.report()["pending"])
        # Restart must not turn a missing receipt into permission to resend.
        self.j=de.Journal(self.j.path,self.scope)
        self.assertEqual(self.j.observe(obs.snapshot,now=self.b.now)["status"],"entry_outcome_unconfirmed")
        self.assertTrue(self.j.report()["pending"])

    def test_linked_close_funding_and_projection_restart(self):
        cid,p,q=self.prepare();seed,_=op.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
        # Explicit previously observed protective leg for offline lineage test.
        seed=replace(seed,protective_ids=(111,222))
        self.b.receipts[111]=dict(id=111,product_id=777,side="sell",reduce_only=True,state="closed",size=q,unfilled_size=0)
        self.b.fills.append(self.fill("exit",111,"sell",q,p.entry-1,.2,self.now+3,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertTrue(obs.fill_chain_complete);self.assertIsNone(obs.close)
        self.assertIn("funding_settlement_unverified",[w["code"] for w in obs.warnings])
        fund=bo.FundingEvidence(self.scope,cid,.01,self.b.now,True,"fixture settlement")
        obs=self.collector.collect(seed=seed,leverage=20,funding_paid=fund)
        self.assertIsNotNone(obs.close,obs.warnings)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,obs.close,now=self.b.now)["status"],"closed")
        self.j=de.Journal(self.j.path,self.scope)
        r=proj.report(self.j,start=0,end=self.b.now+1,as_of=self.b.now)
        self.assertEqual(len(r["trades"]),1)
        row=self.j.report()["closed"][0]
        self.assertIsNotNone(row["exchange_entry_at"])
        self.assertEqual(row["exchange_exit_at"],self.b.now-1)
        self.assertAlmostEqual(r["trades"][0]["net_usd"],-q*.001-.31)
        self.assertIsNone(r["trades"][0]["mfe_usd"])
        self.assertEqual(len(self.j.recovery_memory().reviews),1)
        self.assertFalse(r["broker_independently_verified"])
    def test_authenticated_projection_http_no_mutations(self):
        api=proj.API(self.j,ExistingAPI(),clock=lambda:self.b.now)
        server=HTTPServer(("127.0.0.1",0),proj.mount(Base,api))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        path=proj.PREFIX+"?start=0&end="+str(self.b.now+1)
        def request(method,headers):
            c=HTTPConnection("127.0.0.1",server.server_port,timeout=3)
            try:c.request(method,path,headers=headers);r=c.getresponse();return r.status,r.read()
            finally:c.close()
        try:
            self.assertEqual(request("GET",{})[0],403)
            h={"X-Test-Owner":"yes","Cookie":"pin=test"}
            code,body=request("GET",h)
            self.assertEqual(code,200,body)
            self.assertEqual(len(json.loads(body)["strategies"]),6)
            self.assertEqual(request("POST",h)[0],405)
        finally:server.shutdown();server.server_close();thread.join(timeout=3)

    def test_runtime_protective_lineage_restart_and_close(self):
        cid,p,q=self.prepare();path=self.archive()
        r=self.runtime(path).cycle(leverage=20)
        self.assertEqual(r["lifecycle"],"owned_open",r)
        self.j=de.Journal(self.j.path,self.scope)
        seed,_=op.owned_seed(self.j)
        self.assertEqual(seed.protective_ids,(111,222))
        self.b.receipts[111]=dict(id=111,product_id=777,side="sell",reduce_only=True,state="closed",size=q,unfilled_size=0)
        self.b.fills.append(self.fill("exit",111,"sell",q,p.entry-1,.2,self.now+3,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        funding=bo.FundingEvidence(self.scope,cid,.01,self.b.now,True,"fixture settlement")
        r=self.runtime(path).cycle(leverage=20,funding=funding)
        self.assertEqual(r["lifecycle"],"closed",r)
        self.assertEqual(len(self.j.recovery_memory().reviews),1)
        self.assertEqual(len(proj.report(self.j,start=0,end=self.b.now+1,as_of=self.b.now)["trades"]),1)
    def test_unknown_funding_does_not_invent_learning(self):
        cid,p,q=self.prepare();path=self.archive()
        self.assertEqual(self.runtime(path).cycle(leverage=20)["lifecycle"],"owned_open")
        self.b.receipts[111]=dict(id=111,product_id=777,side="sell",reduce_only=True,state="closed",size=q,unfilled_size=0)
        self.b.fills.append(self.fill("exit",111,"sell",q,p.entry-1,.2,self.now+3,0))
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        r=self.runtime(path).cycle(leverage=20)
        self.assertEqual(r["lifecycle"],"flat_attribution_unverified",r)
        self.assertFalse(self.j.recovery_memory().reviews)
        data=proj.report(self.j,start=0,end=self.b.now+1,as_of=self.b.now)
        self.assertFalse(data["trades"]);self.assertEqual(data["undated_unattributed"],1)

    def test_direct_flat_closure_without_quote_or_history(self):
        cid,p,q=self.prepare()
        seed,_=op.owned_seed(self.j)
        obs=self.collector.collect(seed=seed,leverage=20)
        self.assertEqual(self.j.observe(obs.snapshot,obs.entry,now=self.b.now)["status"],"owned_open")
        self.b.rows=[];self.b.orders=[];self.b.now+=2
        with patch.object(self.b,"ticker",side_effect=AssertionError("quote forbidden")),patch.object(self.b,"fills_page",side_effect=AssertionError("history forbidden")):
            current=bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)
            self.assertEqual(self.j.recognize_flat_closure(current,expected_entry_id=cid,now=self.b.now)["status"],"flat_attribution_unverified")
        self.assertIsNone(self.j.report()["owner"])
        self.assertEqual(len(self.j.accounting_pending(now=self.b.now)),1)

    def test_direct_flat_closure_preserves_ambiguous_submission(self):
        cid,p,q=self.prepare()
        self.b.rows=[];self.b.orders=[]
        current=bo.verify_current_flatness(self.b,self.scope,clock=lambda:self.b.now)
        self.assertEqual(self.j.recognize_flat_closure(current,expected_entry_id=cid,now=self.b.now)["status"],"entry_outcome_unconfirmed")
        self.assertTrue(self.j.report()["pending"])
