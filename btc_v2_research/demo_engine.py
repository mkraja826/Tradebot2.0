"""BTCUSD Demo execution/recovery controller. Transmission defaults to disabled.

Live use requires an independently provisioned authorization callback and fresh gates.
No ambiguous operation is retried; recovery uses authenticated GET-by-ID/client ID.
"""
import hashlib
import hmac
import json
import time
from decimal import Decimal
from urllib.request import Request

from btc_v2_research.demo_execution_contract import DEMO_HOST, AccountIdentity
from btc_v2_research.demo_account_binding import Binding
from btc_v2_research.demo_commission_service import check_evidence
from btc_v2_research.demo_capital import capital, ALLOCATION_TIERS
from btc_v2_research.demo_schema import number
from btc_v2_research.demo_gateway import DemoGateway
from btc_v2_research.demo_http_executor import DemoHTTPExecutor
from btc_v2_research.demo_takeover import inspect_bracket_protection
from btc_v2_research.demo_broker_journal import stamp
from btc_v2_research.demo_protection import plan as adaptive_plan
from btc_v2_research.adaptive_signals import shadow_decision
from btc_v2_research.adaptive_timing import observe, record_attempt
from btc_v2_research.adaptive_exits import initial_stop


def integer(value):
    result = number(value)
    if result != result.to_integral_value():
        raise ValueError("whole_contracts_required")
    return int(result)


def normalized_order(row):
    if row.get("product_id") != 84 or row.get("product_symbol", "BTCUSD") != "BTCUSD":
        raise ValueError("foreign_order")
    if type(row.get("id")) is not int or row["id"] <= 0 or type(row.get("reduce_only")) is not bool:
        raise ValueError("invalid_order_identity")
    size, remaining = integer(row["size"]), integer(row["unfilled_size"])
    if size <= 0 or not 0 <= remaining <= size or row["side"] not in ("buy", "sell"):
        raise ValueError("invalid_order_quantity")
    return dict(id=row["id"], product_id=84, product_symbol="BTCUSD",
                client_order_id=row.get("client_order_id"), side=row["side"],
                size=size, unfilled_size=remaining, reduce_only=row["reduce_only"],
                state=row["state"], stop_price=row.get("stop_price"),
                stop_trigger_method=row.get("stop_trigger_method"),
                stop_order_type=row.get("stop_order_type"),
                bracket_stop_loss_price=row.get("bracket_stop_loss_price"),
                bracket_take_profit_price=row.get("bracket_take_profit_price"),
                created_at=row.get("created_at"))


def capture(transport, evidence, *, clock=time.time,identity_authorization=None):
    started = clock()
    wallet = transport.get("/v2/wallet/balances", envelope=True)
    identity = check_evidence(evidence, wallet["result"], now=clock(),identity_authorization=identity_authorization)
    binding = Binding(evidence["btc_id"], evidence["parent_id"], evidence["gold_id"])
    product = transport.get("/v2/products/BTCUSD")
    ticker = transport.get("/v2/tickers/BTCUSD")
    stamp=number(ticker["timestamp"])/1_000_000
    if not 0<=number(clock())-stamp<=10:
        raise ValueError("stale_broker_quote")
    mark = number(ticker["mark_price"])
    if mark <= 0:
        raise ValueError("invalid_mark")
    leverage = transport.get("/v2/products/84/orders/leverage")
    broad = transport.get("/v2/positions/margined")
    fast = transport.get("/v2/positions", {"product_id": 84})
    # The documented product-scoped endpoint returns only size/entry_price.
    # Attach the verified request scope only to that object form; an explicitly
    # conflicting product ID/symbol must still be rejected, never overwritten.
    if isinstance(fast,dict):fast=[{"product_id":84,**fast}]
    elif not isinstance(fast,list):fast=None
    if not isinstance(broad, list) or fast is None:
        raise ValueError("invalid_positions")
    def active(rows):
        found=[]
        for row in rows:
            if "user_id" in row and str(row["user_id"])!=binding.btc_id:
                raise ValueError("position_account_mismatch")
            size=integer(row["size"])
            if size:
                if row.get("product_id") != 84 or row.get("product_symbol","BTCUSD")!="BTCUSD":
                    raise ValueError("foreign_position")
                entry=number(row["entry_price"])
                if entry <= 0:
                    raise ValueError("invalid_entry_price")
                found.append(dict(product_id=84, symbol="BTCUSD", size=size, entry=format(entry.normalize(),"f")))
        if len(found)>1:
            raise ValueError("ambiguous_position")
        return found
    positions, realtime = active(broad), active(fast)
    if positions != realtime:
        raise ValueError("position_snapshots_disagree")
    raw_orders=transport.pages("/v2/orders", {"states":"open,pending"})
    if any("user_id" in row and str(row["user_id"])!=binding.btc_id for row in raw_orders):
        raise ValueError("order_account_mismatch")
    orders = [normalized_order(row) for row in raw_orders]
    if len({row["id"] for row in orders}) != len(orders):
        raise ValueError("duplicate_venue_order")
    if clock()-started > 30 or clock() < started or not 0<=number(clock())-stamp<=10:
        raise ValueError("snapshot_expired")
    # Verify settlement even when sizing cannot authorize a new entry.
    sizing_by_allocation = {format(tier,".2f"): capital(binding=binding, wallet=wallet, product=product,
        leverage=leverage, mark=mark, allocation=tier) for tier in ALLOCATION_TIERS}
    sizing = sizing_by_allocation["0.20"]
    return dict(wallet=wallet["result"], product=product, positions=positions,
                orders=orders, mark=str(mark), sizing=sizing, sizing_by_allocation=sizing_by_allocation, identity=identity,
                captured_at=clock(), quote_at=float(stamp), binding=binding)


class Engine:
    def __init__(self, *, journal, transport, evidence, key, secret, clock=time.time,
                 sender=None, authorize=None, loss_shadow=None, loss_execution=None):
        self.journal, self.transport, self.evidence = journal, transport, evidence
        self.clock, self.key, self.secret = clock, key, secret
        self.sender = sender if sender is not None else DemoHTTPExecutor(enabled=False)
        # Live authorization must be supplied by the reviewed release integration.
        # No CLI enable switch and no environment-variable arm are provided.
        self.authorize = authorize if authorize is not None else lambda action, snapshot, transaction: False
        # Research-only dependency. The service does not supply it by default.
        self.loss_shadow = loss_shadow
        # Not constructed by the default service. Requires separate release review.
        if loss_execution is not None and loss_execution.journal is not journal:
            raise ValueError("loss_execution_journal_mismatch")
        if loss_execution is not None and loss_shadow is not None:
            raise ValueError("loss_execution_and_shadow_mutually_exclusive")
        self.loss_execution = loss_execution

    def snapshot(self):
        return capture(self.transport, self.evidence, clock=self.clock,
                       identity_authorization=getattr(self,'activation_provider',None))

    def qa(self, event, **fields):
        report = dict(event=event, **fields)
        self.journal.qa(int(self.clock()), report)
        return report

    def adopt(self, first, second, fingerprint, *, initial_risk=None):
        """Durably adopt an independently reviewed stable protected snapshot.

        Both snapshots come from authenticated capture; their stable position and
        order fingerprint must match across >=10 seconds. This performs no writes.
        """
        for snapshot in (first, second):
            self._fresh(snapshot)
            if not all(snapshot["identity"].get(x) is True for x in (
                    "account_identity_verified", "parent_membership_verified", "gold_main_isolation_verified")):
                raise ValueError("identity_unverified")
        if not 10 <= second["captured_at"]-first["captured_at"] <= 30:
            raise ValueError("stable_recovery_window_required")
        if initial_risk is not None:
            if number(initial_risk)<=0:raise ValueError("invalid_original_risk")
            initial_risk=str(number(initial_risk))
        expected = self.journal.adoption_fingerprint(second["positions"], second["orders"],initial_risk)
        if fingerprint != expected or self.journal.adoption_fingerprint(first["positions"], first["orders"],initial_risk) != expected:
            raise ValueError("adoption_snapshot_changed")
        if self.journal.pending():
            raise ValueError("unresolved_intents")
        structural = self._protection(second)
        if not structural["takeover_candidate"]:
            raise ValueError("unverified_existing_protection")
        prior=self.journal.state("position")
        if prior and prior.get("adoption_fingerprint") != expected:
            raise ValueError("existing_recovery_state_requires_review")
        self.journal.adopt_snapshot(second["orders"], dict(position=second["positions"],
            adoption_fingerprint=expected, favorable=second["mark"], initial_risk=initial_risk,
            legacy_recovery_policy="preserve_until_flat" if initial_risk is None and second["positions"] else None,
            maximum_size=abs(second["positions"][0]["size"]) if second["positions"] else 0,
            direction=(1 if second["positions"][0]["size"]>0 else -1) if second["positions"] else 0))
        return self.qa("adoption", status="adopted", order_count=len(second["orders"]),
                       position_count=len(second["positions"]), execution_effect="none")

    def _fresh(self, snapshot):
        age=self.clock()-snapshot["captured_at"]
        if not 0 <= age <= 30 or snapshot["binding"].btc_id != self.journal.account:
            raise ValueError("stale_or_wrong_account_snapshot")

    def attest_legacy_risk(self, first, second, fingerprint, *, order, fills, client_id,
                           reserved_stop, reserved_created):
        """Read-only risk attestation, after stable authenticated production adoption."""
        from btc_v2_research.demo_legacy_risk import establish
        for snapshot in (first,second):
            self._fresh(snapshot)
            if not all(snapshot["identity"].get(k) is True for k in (
                    "account_identity_verified","parent_membership_verified","gold_main_isolation_verified")):
                raise ValueError("identity_unverified")
        if not 10<=second["captured_at"]-first["captured_at"]<=30:
            raise ValueError("stable_recovery_window_required")
        if (self.journal.adoption_fingerprint(first["positions"],first["orders"])!=fingerprint
                or self.journal.adoption_fingerprint(second["positions"],second["orders"])!=fingerprint
                or self.journal.pending() or len(second["positions"])!=1
                or not self._protection(second)["takeover_candidate"]):
            raise ValueError("risk_attestation_snapshot_changed")
        saved=self.journal.state("position")
        if not saved or saved.get("entry_intent") or saved["position"]!=second["positions"]:
            raise ValueError("legacy_adoption_required")
        proof=establish(order=order,fills=fills,position=second["positions"][0],
                        protection=second["orders"],client_id=client_id,account=self.journal.account,
                        reserved_stop=reserved_stop,reserved_created=reserved_created)
        if saved.get("initial_risk") is not None and number(saved["initial_risk"])!=number(proof["initial_risk"]):
            raise ValueError("conflicting_original_risk")
        saved.update(initial_risk=proof["initial_risk"],original_risk_evidence=proof,legacy_recovery_policy=None)
        self.journal.save_state("position",saved)
        return self.qa("original_risk_attestation",status="verified",evidence=proof,execution_effect="none")

    def _protection(self, snapshot):
        orders=[]
        for row in snapshot["orders"]:
            orders.append(dict(id=row["id"], symbol="BTCUSD", product_id=84,
                size=row["unfilled_size"], reduce_only=row["reduce_only"], side=row["side"],
                kind={"stop_loss_order":"stop","take_profit_order":"take_profit"}.get(row["stop_order_type"],"unknown"),
                trigger_method=row["stop_trigger_method"], trigger=row["stop_price"]))
        return inspect_bracket_protection(positions=snapshot['positions'],orders=orders,mark=snapshot['mark'])

    def _recovery_read(self, snapshot, read, *args):
        """Bounded retries for transient read-only recovery failures.

        No sender is reachable here. A stale snapshot or non-transient
        failure must stop the attempt, not extend the authorization window.
        """
        from urllib.error import HTTPError, URLError
        for attempt in range(3):
            self._fresh(snapshot)
            try:
                result=read(*args)
                self._fresh(snapshot)
                return result
            except HTTPError as exc:
                if exc.code not in (408,429,500,502,503,504) or attempt==2:
                    raise
            except (TimeoutError,ConnectionError,URLError):
                if attempt==2:
                    raise
            delay=0.25*(2**attempt)
            if self.clock()-snapshot["captured_at"]+delay>=30:
                raise ValueError("recovery_read_deadline")
            time.sleep(delay)

    def _historical_entry_ack(self, snapshot, intent, payload):
        """Recover a positive filled-entry acknowledgement, never infer absence.

        Only the immutable entry identity can use this fallback. Amendments,
        exits, partial fills and ambiguous records retain their existing gates.
        """
        from btc_v2_research.demo_broker_journal import scope, fill_record
        if payload.get("action")!="entry" or payload.get("target") is not None:
            raise ValueError("historical_entry_only")
        if not all(snapshot["identity"].get(k) is True for k in
                ("account_identity_verified","parent_membership_verified","gold_main_isolation_verified")):
            raise ValueError("historical_entry_identity_unverified")
        if self.journal.state("position") is not None:
            raise ValueError("historical_entry_position_state_present")
        prepared=payload["prepared_at"]
        start=int((prepared-1)*1_000_000);end=int(snapshot["captured_at"]*1_000_000)
        if not 0<start<end or end-start>86_400_000_000:
            raise ValueError("historical_entry_window_invalid")
        params=dict(product_ids="84",start_time=start,end_time=end)
        raw_orders=self._recovery_read(snapshot,self.transport.pages,"/v2/orders/history",params)
        for order in raw_orders:
            scope(order,self.journal.account)
        matches=[o for o in raw_orders if o.get("client_order_id")==intent]
        if len(matches)!=1:
            raise ValueError("historical_entry_identity_ambiguous")
        historical=matches[0]
        row=normalized_order(historical)
        if (row["state"]!="closed" or row["unfilled_size"]!=0 or
                not self._matches("entry",payload["fields"],row,intent,None) or
                not prepared-1<=stamp(historical["created_at"])/1_000_000<=prepared+10):
            raise ValueError("historical_entry_fields_mismatch")
        raw=self._recovery_read(snapshot,self.transport.get,"/v2/orders/"+str(row["id"]))
        scope(raw,self.journal.account)
        if normalized_order(raw)!=row:
            raise ValueError("historical_entry_numeric_read_mismatch")
        fills=[fill_record(f,self.journal.account) for f in self._recovery_read(snapshot,self.transport.pages,"/v2/fills",params)]
        if len({f["id"] for f in fills})!=len(fills):
            raise ValueError("historical_entry_duplicate_fills")
        linked=[f for f in fills if f["order_id"]==row["id"]]
        if (not linked or any(f["side"]!=row["side"] or not start<=f["filled_at_us"]<=end for f in linked)
                or sum(f["quantity"] for f in linked)!=row["size"]):
            raise ValueError("historical_entry_fills_unverified")
        self._fresh(snapshot)
        return row

    def reconcile(self, snapshot):
        self._fresh(snapshot)
        for intent, event, raw, state in self.journal.pending():
            if state != "uncertain":
                # Reserved intents remain explicit; recovery never replays them.
                self.qa("recovery_intent",status="blocked",intent_state="reserved",
                        reason="reserved_before_transmission")
                continue
            payload=json.loads(raw)
            action=payload["action"]
            target=payload.get("target")
            path=(f"/v2/orders/{target}" if target else f"/v2/orders/client_order_id/{intent}")
            try:
                row=normalized_order(self._recovery_read(snapshot,self.transport.get,path))
            except Exception as exc:
                self.qa("recovery",status="uncertain",action=action,error_type=type(exc).__name__)
                self.qa("recovery_intent",status="blocked",intent_state="uncertain",
                        reason="broker_order_lookup_failed",error_type=type(exc).__name__)
                if action!="entry" or target is not None:
                    continue
                try:
                    row=self._historical_entry_ack(snapshot,intent,payload)
                except Exception as history_exc:
                    self.qa("recovery_intent",status="blocked",intent_state="uncertain",
                            reason="historical_entry_evidence_unverified",
                            error_type=type(history_exc).__name__)
                    continue
            try:
                matched=self._matches(action,payload["fields"],row,intent,target)
            except (ValueError,KeyError,TypeError,ArithmeticError):
                matched=False
            if matched:
                position_state=self._entry_state(payload["fields"],snapshot,intent,
                    started_at=payload["prepared_at"]) if action=="entry" else None
                self.journal.acknowledge(intent,row,position_state)
            else:
                self.qa("recovery_intent",status="blocked",intent_state="uncertain",
                        reason="broker_order_fields_mismatch")
        saved=self.journal.state("position")
        position=snapshot["positions"]
        if saved and saved.get("entry_intent") and position:
            bracket=self._discover_brackets(snapshot,saved)
            if bracket and bracket.get("status")=="review_required":
                return self.qa("recovery",status="blocked",reason=bracket["reason"],
                               protection_verified=self._protection(snapshot)["takeover_candidate"],
                               external_amendment_review_required=True)
        unknown=[o for o in snapshot["orders"] if self.journal.owned_order(o["id"]) is None]
        if unknown:
            return self.qa("recovery",status="blocked",reason="unowned_orders",unknown_order_count=len(unknown))
        pending=self.journal.pending()
        if pending:
            return self.qa("recovery",status="blocked",reason="unresolved_intents",
                           pending_count=len(pending),
                           reserved_count=sum(row[3]=="reserved" for row in pending),
                           uncertain_count=sum(row[3]=="uncertain" for row in pending))
        if any(o["reduce_only"] is not True for o in snapshot["orders"]):
            return self.qa("recovery",status="blocked",reason="entry_fill_in_progress")
        if position and saved is None:
            return self.qa("recovery",status="blocked",reason="position_adoption_required")
        if position:
            # Upgrade old read-only adoptions without inventing their entry risk.
            if not saved.get("entry_intent") and saved.get("initial_risk") is None:
                saved["legacy_recovery_policy"]="preserve_until_flat"
            current=position[0]["size"]
            if abs(current)>saved["maximum_size"] or current*saved["direction"]<=0:
                return self.qa("recovery",status="blocked",reason="unexpected_position_change")
            if saved.get("entry_intent") and not saved.get("position_seen"):
                entry=number(position[0]["entry"]);stop=number(saved["entry_fields"]["stop"])
                if (entry-stop)*current<=0:
                    return self.qa("recovery",status="blocked",reason="fill_outside_protective_plan")
                saved["initial_risk"]=str(abs(entry-stop))
            saved.update(position=position,position_seen=True,flat_since=None)
            self.journal.save_state("position",saved)
            protection=self._protection(snapshot)
            return self.qa("recovery",status="protected" if protection["takeover_candidate"] else "repair_required",
                           reason=protection["reason"],position_count=1)
        if snapshot["orders"]:
            return self.qa("recovery",status="blocked",reason="flat_with_remaining_orders")
        if saved:
            if not saved.get("position_seen",bool(saved.get("position"))):
                return self._closed_entry(snapshot,saved)
            since=saved.get("flat_since")
            if since is None:
                saved["flat_since"]=snapshot["captured_at"];self.journal.save_state("position",saved)
                return self.qa("recovery",status="blocked",reason="flat_confirmation_pending")
            if snapshot["captured_at"]-since<10:
                return self.qa("recovery",status="blocked",reason="flat_confirmation_pending")
        self.journal.save_state("position",None)
        return self.qa("recovery",status="flat",reason="authenticated_flat")

    def _closed_entry(self,snapshot,saved):
        """Recover a missed round trip only from complete authenticated evidence."""
        try:
            from btc_v2_research.demo_closed_entry import prove
            if snapshot['positions'] or snapshot['orders'] or not all(snapshot['identity'].get(k) is True for k in
                    ('account_identity_verified','parent_membership_verified','gold_main_isolation_verified')):
                raise ValueError('closed_entry_snapshot_unverified')
            intent=saved['entry_intent'];fields=saved['entry_fields']
            ack=self.journal.acknowledged_entry(intent)
            if ack is None or not self._matches('entry',fields,ack,intent,None):
                raise ValueError('closed_entry_acknowledgement_unverified')
            parent=self.transport.get('/v2/orders/'+str(ack['id']))
            if parent.get('id')!=ack['id']:raise ValueError('closed_parent_identity_mismatch')
            start=int((saved['entry_started_at']-1)*1_000_000);end=int(snapshot['captured_at']*1_000_000)
            if not 0<end-start<=86_400_000_000:raise ValueError('bounded_closed_entry_window_required')
            params=dict(product_ids='84',start_time=start,end_time=end)
            orders=self.transport.pages('/v2/orders/history',params)
            fills=self.transport.pages('/v2/fills',params)
            proof,fp=prove(parent=parent,orders=orders,fills=fills,account=self.journal.account,
                intent=intent,fields=fields,started_at=saved['entry_started_at'],now=snapshot['captured_at'])
            self._fresh(snapshot)
            prior=saved.get('closed_entry_confirmation',{})
            if prior.get('fingerprint')!=fp:
                saved['closed_entry_confirmation']=dict(fingerprint=fp,observed_at=snapshot['captured_at'])
                self.journal.save_state('position',saved)
                return self.qa('recovery',status='blocked',reason='closed_entry_flat_confirmation_pending')
            if snapshot['captured_at']-prior['observed_at']<10:
                return self.qa('recovery',status='blocked',reason='closed_entry_flat_confirmation_pending')
            self.journal.close_proven_entry(intent,[normalized_order(r) for r in proof['children']],proof)
            return self.qa('recovery',status='flat',reason='authenticated_closed_bracket',
                           entry_quantity=proof['entry_quantity'],exit_quantity=proof['exit_quantity'])
        except Exception as exc:
            return self.qa('recovery',status='blocked',reason='entry_position_not_observed',
                           evidence_status='closed_entry_evidence_unverified',error_type=type(exc).__name__)

    def _entry_state(self,fields,snapshot,intent,*,started_at=None):
        return dict(position=[],entry_intent=intent,favorable=snapshot["mark"],
            initial_risk=str(abs(number(snapshot["mark"])-number(fields["stop"]))),
            maximum_size=fields["size"],direction=1 if fields["side"]=="buy" else -1,
            position_seen=False,entry_fields=fields,
            entry_started_at=snapshot["captured_at"] if started_at is None else started_at)

    def _discover_brackets(self,snapshot,saved):
        """Bind unique children to the positively acknowledged atomic bracket.

        A signed parent re-read, exact trigger/side/remaining-size matches and an
        otherwise empty account order set are required. Ambiguity remains blocked.
        """
        fields=saved["entry_fields"];intent=saved["entry_intent"]
        def blocked(reason):
            return self.qa('bracket_reconciliation',status='blocked',reason=reason)
        # Discovery is for unknown orders. Already acknowledged amendments
        # must be compared to their durable order receipts, not initial prices.
        # Never use this path to claim a new order or relax scope validation.
        current=snapshot["orders"]
        keys=("id","product_id","product_symbol","client_order_id","side",
              "size","unfilled_size","reduce_only","stop_order_type","stop_trigger_method")
        if len(current)==2:
            owned=[self.journal.owned_order(o["id"]) for o in current]
            protection_ok=self._protection(snapshot)["takeover_candidate"]
            if all(old is not None for old in owned) and not protection_ok:
                if any(old.get("stop_price")!=o.get("stop_price") or
                       any(old.get(k)!=o.get(k) for k in keys if k not in ("size","unfilled_size"))
                       for old,o in zip(owned,current)):
                    return self.qa("bracket_reconciliation",status="review_required",
                                   reason="external_protection_structure_unverified",
                                   execution_effect="none")
            if protection_ok and all(old is not None and all(old.get(k)==o.get(k) for k in keys)
                   and number(old["stop_price"])==number(o["stop_price"])
                   for old,o in zip(owned,current)):
                return self.qa('bracket_reconciliation',status='verified',
                               reason='durable_existing_bracket_match')
            # Existing ownership is not evidence of who modified the trigger.
            # Never overwrite an acknowledged receipt with an observation.
            if protection_ok and all(old is not None for old in owned):
                def review(reason, **extra):
                    return self.qa("bracket_reconciliation",status="review_required",
                                   reason=reason,execution_effect="none",**extra)
                if not all(all(old.get(k)==o.get(k) for k in keys)
                           for old,o in zip(owned,current)):
                    return review("owned_bracket_scope_changed")
                if self.journal.pending():
                    return review("external_amendment_pending_intents")
                if not all(snapshot["identity"].get(k) is True for k in
                           ("account_identity_verified","parent_membership_verified",
                            "gold_main_isolation_verified")):
                    return review("external_amendment_identity_unverified")
                p=snapshot["positions"][0]
                if p["size"]*saved["direction"]<=0 or abs(p["size"])>saved["maximum_size"]:
                    return review("external_amendment_position_scope_changed")
                changed=[(old,o) for old,o in zip(owned,current)
                         if number(old["stop_price"])!=number(o["stop_price"])]
                try:
                    for old,o in changed:
                        raw=self._recovery_read(snapshot,self.transport.get,
                                                "/v2/orders/"+str(o["id"]))
                        if "user_id" in raw and str(raw["user_id"])!=self.journal.account:
                            return review("external_amendment_account_mismatch")
                        observed=normalized_order(raw)
                        if (any(observed.get(k)!=o.get(k) for k in keys)
                                or number(observed["stop_price"])!=number(o["stop_price"])
                                or observed["state"] not in ("open","pending")):
                            return review("external_amendment_snapshot_disagreement")
                    if len(changed)==1 and changed[0][1]["stop_order_type"]=="stop_loss_order":
                        old,o=changed[0]
                        tighter=(number(o["stop_price"])-number(old["stop_price"]))*p["size"]>0
                        if tighter:
                            return review("external_tighter_stop_observed",
                                          prior_trigger=str(old["stop_price"]),
                                          observed_trigger=str(o["stop_price"]),
                                          protection_verified=True)
                    return review("external_protection_change_requires_review")
                except Exception as exc:
                    return review("external_amendment_read_unverified",error_type=type(exc).__name__)
        stage='acknowledged_parent'
        try:
            # Closed parents can disappear from Delta's client-ID lookup. Use
            # only the numeric ID in our durable, confirmed acknowledgement.
            acknowledged=self.journal.acknowledged_entry(intent)
            if acknowledged is None or not self._matches('entry',fields,acknowledged,intent,None):
                return blocked('acknowledged_parent_unavailable_or_mismatched')
            stage='authenticated_parent_read'
            raw=self.transport.get('/v2/orders/'+str(acknowledged['id']))
            if 'user_id' in raw and str(raw['user_id'])!=self.journal.account:
                return blocked('parent_account_mismatch')
            parent=normalized_order(raw)
            if parent['id']!=acknowledged['id'] or not self._matches('entry',fields,parent,intent,None):
                return blocked('authenticated_parent_mismatch')
            stage='child_validation'
            p=snapshot["positions"][0]
            if p["size"]*saved["direction"]<=0 or abs(p["size"])>saved["maximum_size"]:
                return blocked('position_scope_mismatch')
            children=[o for o in snapshot["orders"] if o["id"]!=parent["id"]]
            if len(children)!=2:return blocked('unexpected_child_count')
            kinds={o["stop_order_type"] for o in children}
            if kinds!={'stop_loss_order','take_profit_order'}:return blocked('unexpected_child_kinds')
            for o in children:
                trigger=fields["stop"] if o["stop_order_type"]=="stop_loss_order" else fields["target"]
                if (o["reduce_only"] is not True or o["side"]!=("sell" if p["size"]>0 else "buy") or
                    o["unfilled_size"]!=abs(p["size"]) or o["stop_trigger_method"]!="mark_price" or
                    number(o["stop_price"])!=number(trigger)):
                    return blocked('child_scope_size_or_trigger_mismatch')
                created=stamp(o["created_at"])/1_000_000
                if not saved['entry_started_at']-1<=created<=snapshot['captured_at']+1:
                    return blocked('child_outside_entry_window')
            stage='durable_child_adoption'
            self.journal.adopt_snapshot(children,saved,origin="atomic_parent_bracket_match")
        except Exception as exc:
            self.qa('bracket_reconciliation',status='blocked',reason='parent_or_child_validation_failed',
                    stage=stage,error_type=type(exc).__name__)
            return

    def _matches(self,action,fields,row,intent,target):
        if target:
            if row["id"]!=target or row["state"] not in ("open","pending","closed"):
                return False
            return (row["reduce_only"] is True and number(row["stop_price"])==number(fields["trigger"])
                    and row["unfilled_size"]==fields["size"] and row["side"]==fields["side"]
                    and row["stop_order_type"]==fields["kind"])
        if row["client_order_id"]!=intent or row["side"]!=fields["side"] or row["size"]!=fields["size"]:
            return False
        if row["state"] not in ("open","pending","closed") or row["reduce_only"] is not (action!="entry"):
            return False
        if action=="protect":
            return (number(row["stop_price"])==number(fields["trigger"]) and
                    row["stop_trigger_method"]=="mark_price" and row["stop_order_type"]==fields["kind"])
        if action=="entry":
            return (number(row["bracket_stop_loss_price"])==number(fields["stop"]) and
                    number(row["bracket_take_profit_price"])==number(fields["target"]))
        return True

    def _signed(self,method,payload):
        body=json.dumps(payload,separators=(",",":"),allow_nan=False).encode()
        stamp=str(int(self.clock()));path="/v2/orders"
        sig=hmac.new(self.secret.encode(),method.encode()+stamp.encode()+path.encode()+body,hashlib.sha256).hexdigest()
        return Request(DEMO_HOST+path,data=body,method=method,headers={"api-key":self.key,
            "timestamp":stamp,"signature":sig,"Content-Type":"application/json","Accept":"application/json"})

    def execute(self, snapshot, *, event, action, **fields):
        try:
            return self._execute(snapshot,event=event,action=action,**fields)
        except Exception as exc:
            self.qa("execution_failure",action=action if action in ("entry","exit","protect","amend") else "invalid",
                    error_type=type(exc).__name__,stage="validation_or_durable_prepare",execution_effect="none_confirmed")
            raise

    def _execute(self, snapshot, *, event, action, **fields):
        """Prepare, journal, claim once, send once, and verify the acknowledgement."""
        self._fresh(snapshot)
        if not 0<=self.clock()-snapshot["quote_at"]<=10:
            raise ValueError("stale_execution_quote")
        if getattr(self,"broker_history",None) is not None and not self.broker_history.ready():
            return self.qa("execution",status="blocked",action=action,
                           reason="broker_history_not_current",execution_effect="none")
        if action not in ("entry","exit","protect","amend"):
            raise ValueError("unsupported_action")
        if not all(snapshot["identity"].get(k) is True for k in (
                "account_identity_verified","parent_membership_verified","gold_main_isolation_verified")):
            raise ValueError("identity_unverified")
        loss_policy=getattr(self,"loss_execution",None)
        if event.startswith("v32:") and loss_policy is None:
            raise ValueError("v32_policy_not_enabled")
        if action=="entry" and loss_policy is not None and not event.startswith("v32:entry:"):
            raise ValueError("v32_entry_event_required")
        previous=self.journal.db.execute("SELECT payload,state FROM intents WHERE event=?",(event,)).fetchone()
        if previous:
            stored=json.loads(previous[0])
            if stored["action"]!=action or any(stored["fields"].get(k)!=v for k,v in fields.items()):
                raise ValueError("conflicting_duplicate_event")
            return self.qa("execution",status=previous[1],action=action,duplicate=True)
        # Recover before considering a new write. Unknown orders must be adopted
        # explicitly; an ambiguous intent blocks every later mutation.
        recovery=self.reconcile(snapshot)
        if recovery["status"]=="blocked":
            return self.qa("execution",status="blocked",action=action,reason=recovery["reason"])
        position=snapshot["positions"]
        saved=self.journal.state("position")
        if position and saved and saved.get("legacy_recovery_policy")=="preserve_until_flat":
            return self.qa("execution",status="blocked",action=action,
                           reason="legacy_position_preserve_until_flat",execution_effect="none")
        if event.startswith("v32:stop:"):
            from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection
            if (action not in ("exit","amend") or not verified_shadow_protection(self.journal,snapshot,recovery)
                    or not loss_policy.stop_matches(snapshot=snapshot,action=action,fields=fields,now=self.clock())):
                raise ValueError("v32_stop_protection_unverified")
            if action=="amend" and not any(o["id"]==fields.get("order_id") and o["stop_order_type"]=="stop_loss_order" for o in snapshot["orders"]):
                raise ValueError("v32_stop_target_mismatch")
        target=None
        if action=="exit" and any(o["reduce_only"] is True and o["stop_order_type"] is None
                                 and o["unfilled_size"]>0 for o in snapshot["orders"]):
            return self.qa("execution",status="blocked",action=action,reason="exit_fill_in_progress")
        if action=="entry":
            if (recovery["status"]!="flat" or type(fields["size"]) is not int
                    or fields["size"]<=0
                    or snapshot["sizing"].get("entry_sizing_verified") is not True
                    or snapshot.get("sizing_by_allocation",{}).get(snapshot["sizing"]["allocation"])!=snapshot["sizing"]):
                raise ValueError("entry_state_or_sizing_mismatch")
            loss_policy=getattr(self,"loss_execution",None)
            if loss_policy is None:
                if fields["size"]!=snapshot["sizing"]["quantity"]:
                    raise ValueError("entry_state_or_sizing_mismatch")
            elif not loss_policy.entry_matches(snapshot=snapshot,fields=fields,now=self.clock()):
                raise ValueError("unverified_recovery_sizing")
            sign=1 if fields["side"]=="buy" else -1 if fields["side"]=="sell" else 0
            mark=number(snapshot["mark"]);stop=number(fields["stop"]);take=number(fields["target"])
            if not sign or min(stop,take)<=0 or sign*(mark-stop)<=0 or sign*(take-mark)<=0:
                raise ValueError("invalid_entry_bracket")
            if stop%Decimal("0.1") or take%Decimal("0.1"):
                raise ValueError("invalid_bracket_tick")
        else:
            if len(position)!=1:
                raise ValueError("position_required")
            size=position[0]["size"]
            if action in ("exit","protect"):
                if fields["side"]!=("sell" if size>0 else "buy") or type(fields["size"]) is not int or not 0<fields["size"]<=abs(size):
                    raise ValueError("reduce_only_size_mismatch")
            if action=="protect":
                if fields["kind"] not in ("stop_loss_order","take_profit_order"):
                    raise ValueError("invalid_protection_kind")
                if any(o["stop_order_type"]==fields["kind"] for o in snapshot["orders"]):
                    raise ValueError("existing_protection_requires_amend")
            if action=="amend":
                fields["size"]=abs(size)
                target=fields["order_id"]
                rows=[o for o in snapshot["orders"] if o["id"]==target]
                if len(rows)!=1 or self.journal.owned_order(target) is None:
                    raise ValueError("unowned_amendment")
                row=rows[0]
                if row["reduce_only"] is not True or row["side"]!=("sell" if size>0 else "buy"):
                    raise ValueError("unsafe_amendment")
                if row["stop_order_type"] not in ("stop_loss_order","take_profit_order"):
                    raise ValueError("unrecognized_protection")
                fields["kind"]=row["stop_order_type"];fields["side"]=row["side"]
                if row["stop_order_type"]=="stop_loss_order" and (number(fields["trigger"])-number(row["stop_price"]))*size<0:
                    raise ValueError("stop_widening_prohibited")
            if action in ("protect","amend"):
                kind=fields["kind"] if action=="protect" else row["stop_order_type"]
                trigger=number(fields["trigger"]);mark=number(snapshot["mark"])
                if trigger<=0 or trigger%Decimal("0.1") or (trigger-mark)*size*(-1 if kind=="stop_loss_order" else 1)<=0:
                    raise ValueError("invalid_protection_trigger")
        payload=dict(symbol="BTCUSD",action=action,target=target,fields=fields,
                     prepared_at=snapshot["captured_at"])
        reviewed=dict(account=self.journal.account,event=event,action=action,target=target,fields=fields,product_id=84)
        if action=="entry":
            reviewed["entry_allocation"]=snapshot["sizing"]["allocation"]
        reviewed=json.loads(json.dumps(reviewed,sort_keys=True,separators=(",",":"),allow_nan=False))
        transaction=dict(payload=reviewed,fingerprint=hashlib.sha256(
            json.dumps(reviewed,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest())
        if self.authorize(action,snapshot,transaction) is not True:
            return self.qa("execution",status="disabled",action=action,execution_effect="none")
        intent,state=self.journal.reserve(event,payload)
        if state!="reserved":
            return self.qa("execution",status=state,action=action,duplicate=True)
        try:
            self.journal.record_operation(intent,action,target)
            if target:
                outgoing=dict(id=target,product_id=84,stop_price=str(fields["trigger"]),size=fields["size"])
                request=self._signed("PUT",outgoing)
            else:
                outgoing=dict(product_id=84,side=fields["side"],size=fields["size"],order_type="market_order",
                              client_order_id=intent,reduce_only=action!="entry")
                if action=="entry":
                    outgoing.update(bracket_stop_loss_price=str(fields["stop"]),bracket_take_profit_price=str(fields["target"]),
                                    bracket_stop_trigger_method="mark_price")
                if action=="protect":
                    outgoing.update(stop_order_type=fields["kind"],stop_price=str(fields["trigger"]),stop_trigger_method="mark_price")
                request=self._signed("POST",outgoing)
            # Recheck authorization immediately before claiming the durable intent.
            self._fresh(snapshot)
            if not 0<=self.clock()-snapshot["quote_at"]<=10:
                raise ValueError("stale_execution_quote")
            loss_policy=getattr(self,"loss_execution",None)
            if action=="entry" and loss_policy is not None and not loss_policy.entry_matches(
                    snapshot=snapshot,fields=fields,now=self.clock()):
                raise ValueError("recovery_sizing_changed_before_send")
            if event.startswith("v32:stop:") and not loss_policy.stop_matches(
                    snapshot=snapshot,action=action,fields=fields,now=self.clock()):
                raise ValueError("v32_stop_proposal_changed_before_send")
            authorized=self.authorize(action,snapshot,transaction) is True
        except Exception:
            self.journal.record_pre_send_abort(intent,"preparation_failed")
            raise
        if not authorized:
            self.journal.record_pre_send_abort(intent,"authorization_withdrawn")
            return self.qa("execution",status="blocked_before_send",action=action)
        # A failed or ambiguous claim must never be interpreted as an unsent abort.
        if not self.journal.claim(intent):
            return self.qa("execution",status="blocked_before_send",action=action)
        try:
            reply=self.sender.send(request)
            if not isinstance(reply,dict) or reply.get("success") is not True:
                raise ValueError("unconfirmed_acknowledgement")
            row=normalized_order(reply["result"])
            if not self._matches(action,fields,row,intent,target):
                raise ValueError("acknowledgement_mismatch")
            position_state=self._entry_state(fields,snapshot,intent) if action=="entry" else None
            self.journal.acknowledge(intent,row,position_state)
            return self.qa("execution",status="confirmed",action=action,
                partial_fill=0<row["size"]-row["unfilled_size"]<row["size"],
                filled_contracts=row["size"]-row["unfilled_size"],execution_effect="order_acknowledged")
        except Exception as exc:
            return self.qa("execution",status="uncertain",action=action,error_type=type(exc).__name__)

    def manage(self,snapshot,*,atr,aligned,flow=None):
        """Adaptive protection without cancelling the existing exchange stop."""
        self._fresh(snapshot)
        recovery=self.reconcile(snapshot)
        if recovery["status"] not in ("protected","repair_required"):
            return recovery
        p=snapshot["positions"][0];size=p["size"];entry=number(p["entry"]);mark=number(snapshot["mark"])
        state=self.journal.state("position")
        favorable=max(number(state["favorable"]),mark) if size>0 else min(number(state["favorable"]),mark)
        stops=[o for o in snapshot["orders"] if o["stop_order_type"]=="stop_loss_order"]
        targets=[o for o in snapshot["orders"] if o["stop_order_type"]=="take_profit_order"]
        if len(stops)!=1:
            return self.qa("management",status="blocked",reason="stop_repair_requires_review")
        stop=number(stops[0]["stop_price"])
        if not state.get("initial_risk"):
            return self.qa("management",status="blocked",reason="original_position_risk_requires_review",
                           legacy_recovery_policy="preserve_until_flat",execution_effect="none")
        risk=number(state["initial_risk"])
        if risk<=0:return self.qa("management",status="blocked",reason="initial_risk_unverified")
        target=number(targets[0]["stop_price"]) if targets else entry+(1 if size>0 else -1)*2*risk
        state.update(favorable=str(favorable),initial_risk=str(risk));self.journal.save_state("position",state)
        proposed=adaptive_plan(size=size,entry=entry,mark=mark,stop=stop,target=target,
            favorable=favorable,atr=atr,initial_risk=risk,tick="0.1",aligned=aligned,flow=flow)
        bucket=int(snapshot["captured_at"])//15
        if proposed["action"]=="exit":
            return self.execute(snapshot,event=f"exit:{bucket}:{size}",action="exit",
                side="sell" if size>0 else "buy",size=abs(size))
        for order in proposed["orders"]:
            kind="stop_loss_order" if order["kind"]=="stop" else "take_profit_order"
            existing=stops if order["kind"]=="stop" else targets
            if existing and (number(existing[0]["stop_price"])!=number(order["trigger"]) or existing[0]["unfilled_size"]!=abs(size)):
                return self.execute(snapshot,event=f"amend:{existing[0]['id']}:{bucket}",action="amend",
                                    order_id=existing[0]["id"],trigger=order["trigger"])
            if not existing:
                return self.execute(snapshot,event=f"protect:{kind}:{bucket}",action="protect",
                    side=order["side"],size=abs(size),kind=kind,trigger=order["trigger"])
        return self.qa("management",status="protected",reason="unchanged_protection")

    def cycle(self,snapshot,market):
        self._fresh(snapshot)
        recovery=self.reconcile(snapshot)
        # Optional V3.2 execution remains disabled in the default service.
        loss_policy=getattr(self,"loss_execution",None)
        if loss_policy is not None and snapshot["positions"]:
            try:
                preview=loss_policy.stop(snapshot=snapshot,recovery=recovery,market=market,now=self.clock())
            except Exception as exc:
                preview=dict(status="withheld",reason="stop_policy_unavailable",error_type=type(exc).__name__,execution_effect="none")
            self.qa("v32_stop_policy",**preview)
            if preview.get("status")=="execution_preview":
                bucket=int(snapshot["captured_at"])//15
                # All mutations still pass through existing durable execution and authorization.
                return self.execute(snapshot,event=f"v32:stop:{bucket}:{preview['action']}",
                                    action=preview["action"],**preview["fields"])
        # Optional V3.2 shadow evidence cannot alter execution or protection.
        shadow=getattr(self,"loss_shadow",None)
        if shadow is not None and snapshot["positions"]:
            try:
                from btc_v2_research.loss_intelligence_shadow import verified_shadow_protection
                proposal=shadow.observe_position(snapshot=snapshot,market=market,
                    saved=self.journal.state("position"),
                    protected=verified_shadow_protection(self.journal,snapshot,recovery),now=self.clock())
                self.qa("v32_stop_shadow",**proposal)
                from btc_v2_research.loss_execution_preview import preview_stop
                preview=preview_stop(journal=self.journal,snapshot=snapshot,recovery=recovery,
                                     proposal=proposal,now=self.clock())
                self.qa("v32_stop_execution_preview",**preview)
            except Exception as exc:
                self.qa("v32_stop_shadow",status="unavailable",error_type=type(exc).__name__,execution_effect="none")
        # Existing positions are managed independently of new entry evidence.
        if snapshot["positions"]:
            observe(self.journal,now=self.clock(),flat=False)
            if market["context"].get("status")!="observed":
                return self.qa("management",status="blocked",reason="market_context_unavailable")
            return self.manage(snapshot,atr=market["context"]["atr"],
                aligned=market["context"].get("hour_trend")== (1 if snapshot["positions"][0]["size"]>0 else -1))
        result=shadow_decision(market["five"],market)
        decision,weighted=result["decision"],result["evidence"]
        allocation=decision["allocation"]
        sizing=snapshot["sizing_by_allocation"].get(allocation)
        asof=market["context"].get("asof")
        fresh=type(asof) in (int,float) and 0<=self.clock()-asof<=90
        conditions=dict(identity=all(snapshot["identity"].get(k) is True for k in (
                "account_identity_verified","parent_membership_verified","gold_main_isolation_verified")),
            fixed_leverage=snapshot["sizing"]["leverage"]==20,
            capital=bool(sizing and sizing["entry_sizing_verified"]),
            recovery=recovery["status"]=="flat",market_freshness=fresh,
            **weighted["conditions"],strategy=decision.get("side") in (-1,1))
        pacing=observe(self.journal,now=self.clock(),asof=asof,decision=decision,evidence=weighted,
            qualified=all(v is True for v in conditions.values()),flat=recovery["status"]=="flat")
        conditions.update(confirmation=pacing["confirmation"],cooldown=pacing["cooldown"])
        from btc_v2_research.entry_diagnostics import explain
        report=self.qa("entry_conditions",conditions=conditions,
            entry_diagnostics=explain(conditions,decision,sizing,pacing),
            failed_conditions=[k for k,v in conditions.items() if v is not True],
            strategy=decision.get("strategy"),regime=market["context"].get("regime"),
            feature_details=weighted["feature_details"],decision=decision["reason"],
            bullish_score=weighted["bullish"],bearish_score=weighted["bearish"],
            raw_bullish=weighted["raw_bullish"],raw_bearish=weighted["raw_bearish"],
            weighted_coverage=weighted["coverage"],allocation_per_entry=allocation,
            selected_quantity=sizing["quantity"] if sizing else 0,
            cooldown_remaining=pacing["cooldown_remaining"],immediate_confirmation=pacing["immediate_confirmation"],
            price_condition_checks=market["context"].get("checks",{}),
            recovery_status=recovery["status"],execution_eligible=bool(
                all(v is True for v in conditions.values()) and
                getattr(self,"activation_provider",None) is not None and self.activation_provider.active()))
        if not all(v is True for v in conditions.values()):return report
        snapshot=dict(snapshot,sizing=sizing)
        side=decision["side"];mark=number(snapshot["mark"])
        bracket=initial_stop(float(mark),side,float(market["context"]["atr"]))
        if not bracket.get("research_eligible"):
            return self.qa("entry_conditions",status="blocked",reason="volatility_bracket_incompatible")
        from decimal import ROUND_FLOOR,ROUND_CEILING
        tick=Decimal("0.1")
        stop=(number(bracket["stop"])/tick).to_integral_value(rounding=ROUND_FLOOR if side>0 else ROUND_CEILING)*tick
        target=(number(bracket["target"])/tick).to_integral_value(rounding=ROUND_CEILING if side>0 else ROUND_FLOOR)*tick
        if shadow is not None:
            try:
                product=snapshot["product"]
                proposal=shadow.observe_entry(sizing=sizing,mark=mark,stop=stop,
                    contract_value=product["contract_value"],taker_fee=product["taker_commission_rate"],
                    slippage_fraction="0.001")
                self.qa("v32_recovery_shadow",**proposal)
                from btc_v2_research.loss_execution_preview import preview_entry
                preview=preview_entry(journal=self.journal,snapshot=snapshot,recovery=recovery,
                                      proposal=proposal,now=self.clock())
                self.qa("v32_entry_execution_preview",**preview)
            except Exception as exc:
                self.qa("v32_recovery_shadow",status="unavailable",error_type=type(exc).__name__,execution_effect="none")
        quantity=sizing["quantity"]
        if loss_policy is not None:
            try:
                preview=loss_policy.entry(snapshot=snapshot,recovery=recovery,stop=stop,now=self.clock())
            except Exception as exc:
                preview=dict(status="withheld",reason="recovery_policy_unavailable",error_type=type(exc).__name__)
            self.qa("v32_entry_policy",**preview)
            if preview.get("status")!="execution_preview" or preview["proposed_quantity"]<=0:
                return self.qa("entry_conditions",status="blocked",reason="v32_recovery_size_unavailable",execution_effect="none")
            quantity=preview["proposed_quantity"]
        record_attempt(self.journal,strength=weighted["strength"])
        entry_event=f"v32:entry:{int(asof)//15}" if loss_policy is not None else f"entry:v31:{int(asof)//15}"
        return self.execute(snapshot,event=entry_event,action="entry",
                            side="buy" if side>0 else "sell",size=quantity,
                            stop=str(stop),target=str(target))
