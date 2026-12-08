import copy
import hashlib
import hmac
import json
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from btc_v2_research.demo_account_binding import Binding
from btc_v2_research.demo_capital import capital
from btc_v2_research.demo_engine import Engine, capture, normalized_order
from btc_v2_research.demo_recovery_journal import RecoveryJournal

NOW=1796040000
PRODUCT=dict(id=84,symbol="BTCUSD",state="live",trading_status="operational",
    contract_type="perpetual_futures",contract_value="0.001",tick_size="0.1",
    settling_asset=dict(symbol="USD"),quoting_asset=dict(symbol="USD"),
    contract_unit_currency="BTC",notional_type="vanilla",is_quanto=False,
    taker_commission_rate="0.0005",initial_margin="0.5",position_size_limit=10000,
    initial_margin_scaling_factor="0",max_leverage_notional="100000")
WALLET=dict(success=True,result=[dict(user_id="11",asset_symbol="USD",available_balance="1000")],
            meta=dict(net_equity="1000"))
EVIDENCE=dict(source="https://demo.delta.exchange/app/account/subaccounts",
    observed_utc=datetime.fromtimestamp(NOW-100,timezone.utc).isoformat(),selected_account="Btc",
    independent_ui_membership_observed=True,btc_margin_mode="isolated",gold_margin_mode="isolated",
    btc_id="11",parent_id="22",gold_id="33")


def protective(oid=10,kind="stop_loss_order",trigger="61000",size=33):
    return dict(id=oid,product_id=84,product_symbol="BTCUSD",client_order_id=None,
        side="buy",size=size,unfilled_size=size,reduce_only=True,state="pending",
        stop_price=trigger,stop_trigger_method="mark_price",stop_order_type=kind,created_at=NOW*1_000_000)


class Venue:
    """Deterministic simulated venue: zero real network capability."""
    def __init__(self):
        self.wallet=copy.deepcopy(WALLET);self.product=copy.deepcopy(PRODUCT)
        self.positions=[];self.orders={};self.calls=[];self.mode=None;self.sequence=100
        self.leverage=20;self.mark="60000";self.fast_override=None
    def get(self,path,params=None,*,envelope=False):
        if path=="/v2/wallet/balances":return copy.deepcopy(self.wallet if envelope else self.wallet["result"])
        if path=="/v2/products/BTCUSD":return copy.deepcopy(self.product)
        if path=="/v2/tickers/BTCUSD":return dict(mark_price=self.mark,timestamp=self.clock()*1_000_000)
        if path=="/v2/products/84/orders/leverage":return dict(product_id=84,leverage=self.leverage)
        if path=="/v2/positions/margined":return copy.deepcopy(self.positions)
        if path=="/v2/positions":return copy.deepcopy(self.positions if self.fast_override is None else self.fast_override)
        if path.startswith("/v2/orders/client_order_id/"):
            cid=path.rsplit("/",1)[1]
            return copy.deepcopy(next(o for o in self.orders.values() if o.get("client_order_id")==cid))
        if path.startswith("/v2/orders/"):return copy.deepcopy(self.orders[int(path.rsplit("/",1)[1])])
        raise AssertionError("unexpected read path")
    def pages(self,path,params):
        if path!="/v2/orders" or params!={"states":"open,pending"}:raise AssertionError("wrong pagination")
        return copy.deepcopy([o for o in self.orders.values() if o["state"] in ("open","pending")])
    def send(self,request):
        self.calls.append(request)
        assert request.full_url=="https://cdn-ind.testnet.deltaex.org/v2/orders"
        stamp=request.get_header("Timestamp")
        signature=hmac.new(b"fake-secret",(request.get_method()+stamp+"/v2/orders").encode()+request.data,hashlib.sha256).hexdigest()
        assert request.get_header("Signature")==signature
        if self.mode=="network_before":raise ConnectionError("private network body must not be logged")
        data=json.loads(request.data)
        if request.get_method()=="PUT":
            row=self.orders[data["id"]];row.update(stop_price=data["stop_price"],size=data["size"],unfilled_size=data["size"])
        else:
            self.sequence+=1
            row=dict(id=self.sequence,product_symbol="BTCUSD",unfilled_size=data["size"],state="pending",**data)
            row.setdefault("stop_price",None);row.setdefault("stop_trigger_method",None);row.setdefault("stop_order_type",None)
            if not data["reduce_only"]:
                filled=data["size"]//2 if self.mode=="partial" else data["size"]
                row.update(unfilled_size=data["size"]-filled,state="open" if self.mode=="partial" else "closed")
                self.positions=[dict(product_id=84,product_symbol="BTCUSD",size=filled if data["side"]=="buy" else -filled,entry_price="60000")]
            elif data.get("stop_order_type") is None:
                filled=data["size"]//2 if self.mode=="partial" else data["size"]
                row.update(state="open" if self.mode=="partial" else "closed",unfilled_size=data["size"]-filled)
                old=self.positions[0]["size"]
                new=old-filled if old>0 else old+filled
                self.positions=[] if new==0 else [dict(self.positions[0],size=new)]
            self.orders[row["id"]]=row
        if self.mode=="timeout_after":raise TimeoutError("secret upstream response")
        reply=copy.deepcopy(row)
        if self.mode=="bad_ack":reply["product_id"]=85
        return dict(success=True,result=reply)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.now=NOW;self.venue=Venue();self.venue.clock=lambda:self.now;self.journal=RecoveryJournal(self.directory.name,"11")
        self.addCleanup(lambda:self.journal.close())
        self.engine=Engine(journal=self.journal,transport=self.venue,evidence=EVIDENCE,
            key="fake-key",secret="fake-secret",clock=lambda:self.now,sender=self.venue,authorize=lambda a,s,t:True)
    def snapshot(self):return self.engine.snapshot()
    def entry(self,event="entry-1"):
        s=self.snapshot()
        return self.engine.execute(s,event=event,action="entry",side="buy",size=s["sizing"]["quantity"],stop="59000",target="62000")
    def adopt(self):
        self.venue.positions=[dict(product_id=84,product_symbol="BTCUSD",size=-33,entry_price="60000")]
        self.venue.orders={10:protective()}
        first=self.snapshot();self.now+=10;second=self.snapshot()
        fp=self.journal.adoption_fingerprint(second["positions"],second["orders"],"1000")
        return self.engine.adopt(first,second,fp,initial_risk="1000")
    def test_default_transmission_is_disabled(self):
        self.engine.authorize=lambda a,s,t:False
        self.assertEqual(self.entry()["status"],"disabled")
        self.assertFalse(self.venue.calls)
    def test_authenticated_atomic_entry_and_partial_fill(self):
        self.venue.mode="partial"
        result=self.entry()
        self.assertEqual(result["status"],"confirmed");self.assertTrue(result["partial_fill"])
        body=json.loads(self.venue.calls[0].data)
        self.assertFalse(body["reduce_only"])
        self.assertEqual(body["bracket_stop_loss_price"],"59000")
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"entry_fill_in_progress")
        self.assertEqual(len(self.venue.calls),1)
    def test_timeout_after_send_restart_reconciles_without_retry(self):
        self.venue.mode="timeout_after"
        self.assertEqual(self.entry()["status"],"uncertain")
        self.journal.close();self.journal=RecoveryJournal(self.directory.name,"11");self.engine.journal=self.journal
        self.venue.mode=None
        self.engine.reconcile(self.snapshot())
        self.assertFalse(self.journal.pending());self.assertEqual(len(self.venue.calls),1)
        self.assertTrue(self.journal.state("position")["position_seen"])
    def test_network_failure_and_missing_order_never_retry(self):
        self.venue.mode="network_before"
        self.assertEqual(self.entry()["status"],"uncertain")
        self.assertEqual(self.entry()["status"],"uncertain")
        self.assertEqual(len(self.venue.calls),1)
        self.assertNotIn("private network",json.dumps(self.journal.qa_recent()))
    def test_duplicate_event_never_resubmits(self):
        self.assertEqual(self.entry()["status"],"confirmed")
        result=self.entry()
        self.assertIn(result["status"],("blocked","confirmed"))
        self.assertEqual(len(self.venue.calls),1)
    def test_invalid_ack_stays_uncertain(self):
        self.venue.mode="bad_ack"
        self.assertEqual(self.entry()["status"],"uncertain")
        self.assertTrue(self.journal.pending())
    def test_adoption_preserves_protection_and_restarts(self):
        self.assertEqual(self.adopt()["status"],"adopted")
        self.assertEqual(self.venue.orders[10]["stop_price"],"61000")
        self.assertFalse(self.venue.calls)
        self.journal.close();self.journal=RecoveryJournal(self.directory.name,"11");self.engine.journal=self.journal
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
    def test_stop_amendment_never_widens_or_cancels(self):
        self.adopt()
        with self.assertRaises(ValueError):
            self.engine.execute(self.snapshot(),event="bad",action="amend",order_id=10,trigger="62000")
        result=self.engine.execute(self.snapshot(),event="good",action="amend",order_id=10,trigger="60500")
        self.assertEqual(result["status"],"confirmed")
        self.assertEqual(self.venue.calls[0].get_method(),"PUT")
        self.assertIn(10,self.venue.orders)
    def test_protective_tp_and_reduce_only_exit(self):
        self.adopt()
        result=self.engine.execute(self.snapshot(),event="tp",action="protect",side="buy",size=33,kind="take_profit_order",trigger="58000")
        self.assertEqual(result["status"],"confirmed")
        result=self.engine.execute(self.snapshot(),event="exit",action="exit",side="buy",size=33)
        self.assertEqual(result["status"],"confirmed")
        self.assertTrue(all(json.loads(r.data)["reduce_only"] for r in self.venue.calls))
    def test_partial_position_decrease_can_resize_stop_atomically(self):
        self.adopt();self.venue.positions[0]["size"]=-20
        result=self.engine.execute(self.snapshot(),event="resize",action="amend",order_id=10,trigger="60500")
        self.assertEqual(result["status"],"confirmed")
        self.assertEqual(self.venue.orders[10]["unfilled_size"],20)

    def test_partial_exit_cannot_create_another_exit_intent(self):
        self.adopt();self.venue.mode="partial"
        self.assertTrue(self.engine.execute(self.snapshot(),event="exit-first",action="exit",side="buy",size=33)["partial_fill"])
        result=self.engine.execute(self.snapshot(),event="exit-next",action="exit",side="buy",size=17)
        self.assertEqual(result["reason"],"exit_fill_in_progress")
        self.assertEqual(len(self.venue.calls),1)
    def test_unowned_order_and_position_increase_block(self):
        self.adopt();self.venue.orders[20]=protective(20)
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"unowned_orders")
        del self.venue.orders[20];self.venue.positions[0]["size"]=-34
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"unexpected_position_change")
    def test_stable_adoption_fingerprint_required(self):
        self.venue.positions=[dict(product_id=84,product_symbol="BTCUSD",size=-33,entry_price="60000")]
        self.venue.orders={10:protective()}
        one=self.snapshot();self.now+=10;two=self.snapshot()
        with self.assertRaises(ValueError):self.engine.adopt(one,two,"wrong")
        self.assertIsNone(self.journal.state("position"))

    def test_original_risk_is_not_invented_from_a_trailed_legacy_stop(self):
        self.adopt();state=self.journal.state("position");state["initial_risk"]=None;self.journal.save_state("position",state)
        self.assertEqual(self.engine.manage(self.snapshot(),atr=300,aligned=True)["reason"],"original_position_risk_requires_review")
        self.assertFalse(self.venue.calls)
    def test_flat_position_lag_cannot_allow_new_entry(self):
        self.entry();self.venue.positions=[]
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"entry_position_not_observed")
    def test_snapshot_disagreement_or_foreign_account_blocks(self):
        self.venue.fast_override=[dict(product_id=84,size=1,entry_price="60000")]
        with self.assertRaises(ValueError):self.snapshot()

    def test_documented_product_scoped_position_without_id_is_compared(self):
        self.venue.positions=[dict(product_id=84,product_symbol="BTCUSD",size=-33,entry_price="60000")]
        self.venue.fast_override=dict(size=-33,entry_price="60000.00000000")
        self.assertEqual(self.snapshot()["positions"][0]["size"],-33)
        self.venue.fast_override=dict(size=-33,entry_price="60000",product_id=85)
        with self.assertRaises(ValueError):self.snapshot()
        self.venue.fast_override=None;self.venue.wallet["result"][0]["user_id"]="22"
        with self.assertRaises(ValueError):self.snapshot()
    def test_settlement_leverage_fee_buffer_and_insufficient_margin(self):
        s=self.snapshot();self.assertEqual(s["sizing"]["quantity"],66)
        self.venue.wallet["result"][0]["available_balance"]="0"
        self.assertEqual(self.snapshot()["sizing"]["quantity"],0)
        self.venue.leverage=19
        with self.assertRaises(ValueError):self.snapshot()
        self.venue.leverage=20;self.venue.product["settling_asset"]["symbol"]="INR"
        with self.assertRaises(ValueError):self.snapshot()
    def test_journal_rejects_other_account(self):
        with self.assertRaises(ValueError):RecoveryJournal(self.directory.name,"22")

    def test_ack_storage_failure_rolls_back_and_recovers_after_restart(self):
        with patch.object(self.journal,"_store_owned",side_effect=OSError("disk failure")):
            self.assertEqual(self.entry()["status"],"uncertain")
        self.assertTrue(self.journal.pending())
        self.assertEqual(self.journal.db.execute("SELECT COUNT(*) FROM venue_orders").fetchone()[0],0)
        self.engine.reconcile(self.snapshot())
        self.assertFalse(self.journal.pending());self.assertEqual(len(self.venue.calls),1)

    def test_amend_timeout_recovers_by_id_without_repeating_put(self):
        self.adopt();self.venue.mode="timeout_after"
        result=self.engine.execute(self.snapshot(),event="amend-timeout",action="amend",order_id=10,trigger="60500")
        self.assertEqual(result["status"],"uncertain")
        self.venue.mode=None;self.engine.reconcile(self.snapshot())
        self.assertFalse(self.journal.pending());self.assertEqual(len(self.venue.calls),1)

    def test_permission_withdrawn_before_claim_never_sends(self):
        calls=[]
        def permit(action,snapshot,transaction):
            calls.append(action);return len(calls)==1
        self.engine.authorize=permit
        self.assertEqual(self.entry()["status"],"blocked_before_send")
        self.assertFalse(self.venue.calls)
        self.assertFalse(self.journal.pending())
        intent,state=self.journal.db.execute("SELECT id,state FROM intents").fetchone()
        self.assertEqual(state,"rejected")
        self.assertEqual(self.journal.state("pre_send_abort:"+intent)["reason"],"authorization_withdrawn")

    def test_pre_send_preparation_error_does_not_strand_reservation(self):
        with patch.object(self.engine,"_signed",side_effect=ValueError("synthetic signing failure")):
            with self.assertRaises(ValueError):
                self.entry()
        self.assertFalse(self.venue.calls)
        self.assertFalse(self.journal.pending())
        intent,state=self.journal.db.execute("SELECT id,state FROM intents").fetchone()
        self.assertEqual(state,"rejected")
        self.assertEqual(self.journal.state("pre_send_abort:"+intent)["reason"],"preparation_failed")

    def test_claimed_intent_cannot_be_retired_as_unsent(self):
        self.venue.mode="network_before"
        self.assertEqual(self.entry()["status"],"uncertain")
        intent=self.journal.pending()[0][0]
        self.assertFalse(self.journal.record_pre_send_abort(intent,"preparation_failed"))
        self.assertEqual(self.journal.pending()[0][3],"uncertain")
        self.assertIsNone(self.journal.state("pre_send_abort:"+intent))
        self.assertEqual(len(self.venue.calls),1)


    def test_matching_atomic_children_are_durably_owned(self):
        self.entry();size=self.venue.positions[0]["size"]
        stop=protective(200,trigger="59000",size=size);stop["side"]="sell"
        target=protective(201,kind="take_profit_order",trigger="62000",size=size);target["side"]="sell"
        self.venue.orders.update({200:stop,201:target})
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        self.assertIsNotNone(self.journal.owned_order(200))
        self.assertIsNotNone(self.journal.owned_order(201))

    def atomic_children(self, *, created_at=None):
        size=self.venue.positions[0]['size']
        stop=protective(200,trigger='59000',size=size)
        target=protective(201,kind='take_profit_order',trigger='62000',size=size)
        for row in (stop,target):
            row['side']='sell'
            if created_at is not None:row['created_at']=created_at
        self.venue.orders.update({200:stop,201:target})

    def test_closed_parent_numeric_id_and_iso_children_survive_restart_without_resending(self):
        self.entry();self.atomic_children(created_at=datetime.fromtimestamp(NOW,timezone.utc).isoformat())
        self.journal.close();self.journal=RecoveryJournal(self.directory.name,'11');self.engine.journal=self.journal
        original=self.venue.get
        def read(path,*args,**kwargs):
            if '/client_order_id/' in path:raise AssertionError('closed parent must use acknowledged numeric ID')
            return original(path,*args,**kwargs)
        before=len(self.venue.calls)
        with patch.object(self.venue,'get',side_effect=read):
            self.assertEqual(self.engine.reconcile(self.snapshot())['status'],'protected')
        self.assertEqual(len(self.venue.calls),before)
        for oid in (200,201):self.assertIsNotNone(self.journal.owned_order(oid))
        self.assertTrue(self.journal.state('position')['position_seen'])

    def test_durably_acknowledged_amended_bracket_is_not_rediscovered(self):
        self.entry();self.atomic_children()
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        self.venue.orders[200]["stop_price"]="59500"
        self.journal.own(normalized_order(self.venue.orders[200]),"submitted")
        before=len(self.venue.calls)
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        report=next(r for r in self.journal.qa_recent() if r["event"]=="bracket_reconciliation")
        self.assertEqual(report["reason"],"durable_existing_bracket_match")
        self.assertEqual(len(self.venue.calls),before)

    def test_durably_acknowledged_target_amendment_is_not_rediscovered(self):
        self.entry();self.atomic_children()
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        self.venue.orders[201]["stop_price"]="63000"
        self.journal.own(normalized_order(self.venue.orders[201]),"submitted")
        before=len(self.venue.calls)
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        report=next(r for r in self.journal.qa_recent() if r["event"]=="bracket_reconciliation")
        self.assertEqual(report["reason"],"durable_existing_bracket_match")
        self.assertEqual(len(self.venue.calls),before)

    def test_unacknowledged_changed_child_does_not_use_existing_match(self):
        self.entry();self.atomic_children()
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        self.venue.orders[200]["stop_price"]="59500"
        before=len(self.venue.calls)
        result=self.engine.reconcile(self.snapshot())
        report=next(r for r in self.journal.qa_recent() if r["event"]=="bracket_reconciliation")
        self.assertEqual(report["reason"],"external_tighter_stop_observed")
        self.assertEqual(report["status"],"review_required")
        self.assertTrue(result["protection_verified"])
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(self.journal.owned_order(200)["stop_price"],"59000")
        self.assertEqual(len(self.venue.calls),before)

    def test_external_widened_stop_and_target_require_review(self):
        self.entry();self.atomic_children()
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        before=len(self.venue.calls)
        for oid,trigger in ((200,"58500"),(201,"63000")):
            original=self.venue.orders[oid]["stop_price"]
            self.venue.orders[oid]["stop_price"]=trigger
            self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],
                             "external_protection_change_requires_review")
            self.assertEqual(self.journal.owned_order(oid)["stop_price"],original)
            self.venue.orders[oid]["stop_price"]=original
        self.assertEqual(len(self.venue.calls),before)

    def test_external_change_signed_read_disagreement_is_not_accepted(self):
        self.entry();self.atomic_children()
        self.engine.reconcile(self.snapshot())
        self.venue.orders[200]["stop_price"]="59500"
        snapshot=self.snapshot()
        self.venue.orders[200]["stop_price"]="59600"
        self.assertEqual(self.engine.reconcile(snapshot)["reason"],
                         "external_amendment_snapshot_disagreement")
        self.assertEqual(self.journal.owned_order(200)["stop_price"],"59000")

    def test_external_short_stop_tightening_preserves_original_receipt(self):
        snap=self.snapshot()
        self.engine.execute(snap,event="short-entry",action="entry",side="sell",
            size=snap["sizing"]["quantity"],stop="61000",target="58000")
        size=abs(self.venue.positions[0]["size"])
        self.venue.orders.update({200:protective(200,trigger="61000",size=size),
            201:protective(201,kind="take_profit_order",trigger="58000",size=size)})
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        before=len(self.venue.calls)
        receipts=self.journal.db.execute("SELECT count(*) FROM operation_receipts").fetchone()[0]
        self.venue.orders[200]["stop_price"]="60300"
        result=self.engine.reconcile(self.snapshot())
        self.assertEqual(result["reason"],"external_tighter_stop_observed")
        self.assertTrue(result["protection_verified"])
        self.assertEqual(self.journal.owned_order(200)["stop_price"],"61000")
        self.assertEqual(self.journal.db.execute("SELECT count(*) FROM operation_receipts").fetchone()[0],receipts)
        self.assertEqual(len(self.venue.calls),before)

    def test_external_stop_crossing_mark_requires_review(self):
        self.entry();self.atomic_children()
        self.engine.reconcile(self.snapshot())
        self.venue.orders[200]["stop_price"]="61000"
        before=len(self.venue.calls)
        result=self.engine.reconcile(self.snapshot())
        self.assertEqual(result["reason"],"external_protection_structure_unverified")
        self.assertFalse(result["protection_verified"])
        self.assertEqual(len(self.venue.calls),before)

    def test_external_change_prevents_automatic_amendment(self):
        self.entry();self.atomic_children()
        self.engine.reconcile(self.snapshot())
        self.venue.orders[200]["stop_price"]="59500"
        before=len(self.venue.calls)
        result=self.engine.execute(self.snapshot(),event="external-amend-test",
                                   action="amend",order_id=200,trigger="59600")
        self.assertEqual(result["status"],"blocked")
        self.assertEqual(result["reason"],"external_tighter_stop_observed")
        self.assertEqual(len(self.venue.calls),before)
        self.assertEqual(self.journal.owned_order(200)["stop_price"],"59000")

    def test_iso_child_timestamps_are_accepted_in_the_original_entry_window(self):
        self.entry();self.atomic_children(created_at=datetime.fromtimestamp(NOW+.25,timezone.utc).isoformat())
        self.assertEqual(self.engine.reconcile(self.snapshot())['status'],'protected')

    def test_invalid_naive_old_or_future_child_timestamps_remain_unowned(self):
        self.entry();self.atomic_children()
        for value in ('not-a-timestamp',datetime.fromtimestamp(NOW,timezone.utc).replace(tzinfo=None).isoformat(),
                      datetime.fromtimestamp(NOW-2,timezone.utc).isoformat(),
                      datetime.fromtimestamp(NOW+2,timezone.utc).isoformat()):
            with self.subTest(timestamp=value):
                self.venue.orders[200]['created_at']=value
                self.assertEqual(self.engine.reconcile(self.snapshot())['reason'],'unowned_orders')
                self.assertIsNone(self.journal.owned_order(200));self.assertIsNone(self.journal.owned_order(201))

    def test_missing_acknowledged_parent_never_claims_matching_children(self):
        self.entry();self.atomic_children()
        with self.journal.db:self.journal.db.execute("UPDATE operation_receipts SET payload='{}'")
        self.assertEqual(self.engine.reconcile(self.snapshot())['reason'],'unowned_orders')
        self.assertIsNone(self.journal.owned_order(200));self.assertIsNone(self.journal.owned_order(201))

    def test_numeric_parent_response_identity_mismatch_never_claims_children(self):
        self.entry();self.atomic_children()
        parent=next(o for o in self.venue.orders.values() if o.get('client_order_id'))
        parent['client_order_id']='another-entry'
        self.assertEqual(self.engine.reconcile(self.snapshot())['reason'],'unowned_orders')
        self.assertIsNone(self.journal.owned_order(200));self.assertIsNone(self.journal.owned_order(201))

    def test_numeric_parent_wrong_account_or_order_id_never_claims_children(self):
        self.entry();self.atomic_children()
        original=self.venue.get
        for changes in (dict(user_id='22'),dict(id=999)):
            def read(path,*args,**kwargs):
                value=original(path,*args,**kwargs)
                return dict(value,**changes) if path.startswith('/v2/orders/') else value
            with self.subTest(changes=changes),patch.object(self.venue,'get',side_effect=read):
                self.assertEqual(self.engine.reconcile(self.snapshot())['reason'],'unowned_orders')
                self.assertIsNone(self.journal.owned_order(200));self.assertIsNone(self.journal.owned_order(201))

    def test_parent_read_failure_is_redacted_and_does_not_retry_or_write(self):
        self.entry();self.atomic_children();original=self.venue.get;reads=[];before=len(self.venue.calls)
        def read(path,*args,**kwargs):
            if path.startswith('/v2/orders/'):
                reads.append(path);raise ConnectionError('private upstream token must not appear')
            return original(path,*args,**kwargs)
        with patch.object(self.venue,'get',side_effect=read):
            self.assertEqual(self.engine.reconcile(self.snapshot())['reason'],'unowned_orders')
        self.assertEqual(len(reads),1);self.assertEqual(len(self.venue.calls),before)
        report=next(r for r in self.journal.qa_recent() if r['event']=='bracket_reconciliation')
        self.assertEqual(report['stage'],'authenticated_parent_read')
        self.assertEqual(report['error_type'],'ConnectionError')
        self.assertNotIn('private upstream',json.dumps(report))

    def test_restart_retains_original_entry_time_for_bracket_ownership(self):
        self.venue.mode="timeout_after";self.entry();self.venue.mode=None;self.now+=60
        size=self.venue.positions[0]["size"]
        stop=protective(200,trigger="59000",size=size);stop["side"]="sell"
        target=protective(201,kind="take_profit_order",trigger="62000",size=size);target["side"]="sell"
        self.venue.orders.update({200:stop,201:target})
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"protected")
        self.assertEqual(self.journal.state("position")["entry_started_at"],NOW)

    def test_mismatched_atomic_child_is_not_claimed(self):
        self.entry();size=self.venue.positions[0]["size"]
        stop=protective(200,trigger="58999",size=size);stop["side"]="sell"
        target=protective(201,kind="take_profit_order",trigger="62000",size=size);target["side"]="sell"
        self.venue.orders.update({200:stop,201:target})
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"unowned_orders")
        self.assertIsNone(self.journal.owned_order(200))

    def test_stable_flat_recovery_requires_two_snapshots(self):
        self.adopt();self.engine.reconcile(self.snapshot());self.venue.positions=[];self.venue.orders={}
        self.assertEqual(self.engine.reconcile(self.snapshot())["reason"],"flat_confirmation_pending")
        self.now+=10
        self.assertEqual(self.engine.reconcile(self.snapshot())["status"],"flat")

    def test_adaptive_management_tightens_stop_only(self):
        self.adopt();self.venue.mark="57000"
        result=self.engine.manage(self.snapshot(),atr=300,aligned=True)
        self.assertEqual(result["status"],"confirmed")
        self.assertLessEqual(float(self.venue.orders[10]["stop_price"]),61000)
        self.assertTrue(all(r.get_method()!="DELETE" for r in self.venue.calls))

    def test_invalid_exit_is_a_durable_redacted_failure(self):
        self.adopt()
        with self.assertRaises(ValueError):
            self.engine.execute(self.snapshot(),event="oversized-exit",action="exit",side="buy",size=34)
        row=self.journal.qa_recent()[0]
        self.assertEqual(row["event"],"execution_failure")
        self.assertEqual(row["error_type"],"ValueError")
        self.assertNotIn("fake-secret",json.dumps(row))

    def test_entry_qa_records_every_gate_without_enabling_transmission(self):
        self.engine.authorize=lambda a,s,t:False
        context=dict(status="observed",asof=NOW,atr=300,hour_trend=1,
            regime=dict(trend="bullish",volatility="normal"),candidates=dict(continuation=1),
            checks=dict(ema9_15m=60000,ema21_15m=59900,prior_high=61000,prior_low=59000))
        from btc_v2_research.weighted_entry import WEIGHTS
        weighted=dict(asof=NOW,features=dict.fromkeys(WEIGHTS,.8))
        end=NOW//300*300
        five=[dict(time=end-(22-i)*300,open=60000,high=60100,low=59900,close=60000) for i in range(22)]
        first=self.engine.cycle(self.snapshot(),dict(context=context,weighted=weighted,five=five))
        self.assertFalse(first["conditions"]["confirmation"])
        self.now+=15
        context["asof"]=weighted["asof"]=self.now
        result=self.engine.cycle(self.snapshot(),dict(context=context,weighted=weighted,five=five))
        self.assertEqual(result["status"],"disabled")
        conditions=next(x for x in self.journal.qa_recent() if x["event"]=="entry_conditions")
        self.assertTrue(all(conditions["conditions"].values()))
        self.assertFalse(self.venue.calls)

    def test_authorization_fingerprint_binds_exact_order_fields(self):
        seen=[]
        self.engine.authorize=lambda a,s,t:seen.append(t) or False
        s=self.snapshot();size=s["sizing"]["quantity"]
        for stop in ("59000","58900"):
            self.engine.execute(s,event="approval",action="entry",side="buy",size=size,stop=stop,target="62000")
        self.assertNotEqual(seen[0]["fingerprint"],seen[1]["fingerprint"])
        self.assertEqual(seen[0]["payload"]["product_id"],84)
        self.assertFalse(self.venue.calls)


if __name__=="__main__":unittest.main()
