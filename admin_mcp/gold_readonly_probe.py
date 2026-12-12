"""Read-only Gold demo evidence probe. No journal or exchange mutations.

Run only from a verified Gold review source tree under its service identity.
The caller supplies the already provisioned Gold-only environment privately.
Never treat a successful replay as a live journal repair or activation approval.
"""
import json
import hashlib
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal,InvalidOperation

def position_identity(rows):
    """Bind every broker position field except the changing market quote.

    Reconciliation still receives the full authenticated snapshots. Quantity,
    owner, entry cost, margin and every unknown field remain in this identity.
    A changing mark must not invalidate a pause while exposure is unchanged.
    """
    if type(rows) is not list:raise ValueError('position list required')
    result=[]
    for row in rows:
        if type(row) is not dict:raise ValueError('position object required')
        if 'mark_price' in row:
            value=row['mark_price']
            try:
                mark=Decimal(str(value))
                if type(value) not in (int,float,str) or not mark.is_finite() or mark<=0:
                    raise ValueError('invalid position mark')
            except InvalidOperation:raise ValueError('invalid position mark') from None
        result.append({k:v for k,v in row.items() if k!='mark_price'})
    return result

# Match the existing Gold journal writer's bounded SQLite wait. Freshness and
# the outer evidence-process deadline still fail closed on a busy writer.
JOURNAL_READ_TIMEOUT_SECONDS=10


def _open_journal(root,name):
    if name not in ('episodes.sqlite','orders.sqlite'):raise ValueError('invalid journal name')
    p=Path(root)/name
    if p.is_symlink() or not p.is_file():raise ValueError('invalid journal')
    db=sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True,timeout=JOURNAL_READ_TIMEOUT_SECONDS)
    try:db.execute("PRAGMA query_only=ON")
    except BaseException:
        db.close();raise
    return db


def probe(env,root,*,current_flat_only=False):
    from recover_trading.broker import DeltaDemo,DEMO_API,BrokerError
    from recover_trading.gold_v2_runtime import config
    from recover_trading.gold_v2_controller import verify_account,outstanding,VERSION
    from recover_trading.gold_v2_recovery import numeric_receipt,known_brackets,protective_receipts
    from recover_trading.gold_v2_episode import reconcile,d
    from recover_trading.lifecycle import pages,normalize_fill,fills_since
    from recover_trading.position_preview import observe
    if DEMO_API!="https://cdn-ind.testnet.deltaex.org":
        raise PermissionError("demo endpoint required")
    class ReadOnlyDemo(DeltaDemo):
        def _request(self,method,path,*,params=None,payload=None,auth=False,envelope=False):
            if method!="GET" or payload is not None:raise PermissionError("GET only")
            return super()._request(method,path,params=params,payload=None,auth=auth,envelope=envelope)
    gold,btc,main,key,secret,allocation=config(env)
    broker=ReadOnlyDemo(key,secret)
    account=verify_account(broker,gold)
    product=broker.product("XAUTUSD");pid=product.get("id")
    if (product.get("symbol")!="XAUTUSD" or type(pid) is not int or pid<=0
        or product.get("contract_unit_currency")!="XAUT"
        or product.get("settling_asset",{}).get("symbol")!="USD"
        or product.get("quoting_asset",{}).get("symbol")!="USD"
        or product.get("notional_type")!="vanilla"):
        raise ValueError("wrong Gold product")
    def scoped(rows):
        if not isinstance(rows,list):raise ValueError("invalid rows")
        for row in rows:
            if not isinstance(row,dict) or str(row.get("product_id"))!=str(pid):
                raise ValueError("wrong product row")
            if row.get("user_id") is not None and str(row["user_id"])!=account:
                raise ValueError("wrong account row")
        return rows
    def snapshot():
        pos=[r for r in scoped(broker.margined_positions(pid)) if d(r["size"])]
        orders,complete=pages(broker.active_orders_page,pid)
        return dict(symbol="XAUTUSD",observed=int(time.time()),positions=pos,
                    active_orders=scoped(orders),active_orders_complete=complete)
    with closing(_open_journal(root,"episodes.sqlite")) as ep,closing(_open_journal(root,"orders.sqlite")) as orders:
        for db in (ep,orders):
            if db.execute("SELECT account_id FROM gold_v2_runtime_owner WHERE singleton=1").fetchall()!=[(account,)]:
                raise ValueError("wrong journal owner")
        episodes=SimpleNamespace(db=ep)
        seeds=outstanding(episodes)
        start=snapshot()
        out=dict(symbol="XAUTUSD",environment="demo",demo_identity_verified=True,
                 account_identity_sha256=hashlib.sha256(account.encode()).hexdigest(),
                 outstanding_episodes=len(seeds),journal_read_only=True,broker_requests="GET only",
                 recovery_replay_status="not_attempted",journal_consistency_verified=False,
                 exclusive_controller_verified=False,operation_authorized=False,execution_effect="none")
        out["unresolved_order_count"]=orders.execute("SELECT count(*) FROM orders WHERE status IN ('submitting','unknown')").fetchone()[0]
        out["pending_management_count"]=orders.execute("SELECT count(*) FROM management_attempts WHERE symbol='XAUTUSD' AND status IN ('attempting','outcome_unverified','partial_result_unverified')").fetchone()[0]
        if current_flat_only and not start["positions"] and not start["active_orders"] and start["active_orders_complete"] is True:
            # Current exposure is independent of historical replay.
            end=snapshot()
            v=observe(end,"XAUTUSD",int(time.time()))
            after=outstanding(episodes)
            out.update(position_state=v["position_state"],bracket_state=v["bracket_state"],
                active_orders_complete=end["active_orders_complete"],
                broker_snapshot_unchanged=(position_identity(start["positions"])==position_identity(end["positions"])
                    and start["active_orders"]==end["active_orders"]
                    and start["active_orders_complete"]==end["active_orders_complete"]),
                outstanding_episodes_after_read=len(after),observed_at=int(time.time()),
                historical_replay_skipped=True,complete_fill_history=False,
                recovery_replay_status="historical_replay_not_attempted",
                journal_reconciliation_verified=False)
            evidence=dict(account=account,product_id=pid,positions=position_identity(end["positions"]),
                active_orders=end["active_orders"],active_orders_complete=end["active_orders_complete"],
                outstanding_episodes=len(seeds),unresolved_order_count=out["unresolved_order_count"],
                pending_management_count=out["pending_management_count"])
            out["broker_evidence_digest"]=hashlib.sha256(json.dumps(evidence,sort_keys=True,
                separators=(",",":"),allow_nan=False).encode()).hexdigest()
            return out
        fills=[];complete=False
        if len(seeds)<=1:
            if len(seeds)==1:
                raw,complete=fills_since(broker,pid,seeds[0][1]['flat_observed_at'])
                out['fill_history_scope']='post_episode_anchor'
            else:
                raw,complete=pages(broker.fills_page,pid)
                out['fill_history_scope']='account_history'
            fills=[normalize_fill(f)[1] for f in scoped(raw)]
            out['complete_fill_history']=complete
        if len(seeds)==1:
            cid,seed=seeds[0]
            if seed.get("account_id")!=account or seed.get("product_id")!=pid:raise ValueError("wrong episode scope")
            try:receipt=broker.order(cid)
            except BrokerError as exc:
                if exc.exchange_code!="order_not_found":raise
                row=orders.execute("SELECT symbol,status,detail FROM orders WHERE client_id=?",(cid,)).fetchone()
                if not row or row[:2]!=("XAUTUSD","acknowledged"):raise ValueError("no authenticated entry receipt")
                receipt=numeric_receipt(broker,json.loads(row[2]),client_id=cid,account=account,
                            product_id=pid,side=seed["side"],size=seed["size"],reduce_only=False)
            if str(receipt.get("user_id"))!=account:raise ValueError("wrong entry account")
            reductions=[]
            for detail, in orders.execute("""SELECT a.detail FROM management_attempts a JOIN management_shadow s ON s.id=a.proposal_id
                WHERE a.symbol='XAUTUSD' AND a.action IN ('reduce','close') AND a.status='verified'
                AND s.model IN (?,?) AND a.created>=?""",("gold-v2-controller.1",VERSION,int(seed["flat_observed_at"]))):
                item=json.loads(detail)
                try:r=broker.order(item["client_id"])
                except BrokerError as exc:
                    if exc.exchange_code!="order_not_found":raise
                    local=item["receipt"]
                    r=numeric_receipt(broker,local,client_id=item["client_id"],account=account,product_id=pid,
                                      side="sell" if seed["side"]=="buy" else "buy",size=local["size"],reduce_only=True)
                if r.get("client_order_id")!=item["client_id"]:raise ValueError("wrong reduction")
                reductions.append(r)
            known=known_brackets(episodes,seed)
            reductions.extend(protective_receipts(broker,seed,fills,receipt,reductions,known))
            if any(str(r.get("user_id"))!=account for r in reductions):raise ValueError("wrong reduction account")
            end=snapshot()
            result=reconcile(seed,receipt,fills,reductions,end,now=int(time.time()),complete=complete)
            latest=ep.execute('SELECT result FROM gold_v2_episode_observations WHERE client_id=? ORDER BY observed_at DESC LIMIT 1',(cid,)).fetchone()
            stored=json.loads(latest[0]) if latest else None
            out['journal_reconciliation_verified']=(result.get('status')=='owned_open' and type(stored) is dict
                and all(stored.get(k)==result.get(k) for k in ('status','client_id','size','entry_price','fill_ids')))
            out.update(recovery_replay_status=result["status"],complete_fill_history=complete,
                       historical_legs=len(known),authenticated_reductions=len(reductions),
                       outstanding_episodes_after_read=len(outstanding(episodes)))
            # Bind the actual authenticated evidence, not just summary counts.
            # Observation wall-clock fields are checked for freshness separately
            # and must not invalidate an otherwise identical approval binding.
            evidence=dict(account=account,product_id=pid,seed=seed,receipt=receipt,
                          fills=fills,reductions=reductions,positions=position_identity(end["positions"]),
                          active_orders=end["active_orders"])
            out["broker_evidence_digest"]=hashlib.sha256(json.dumps(evidence,sort_keys=True,
                separators=(",",":"),allow_nan=False).encode()).hexdigest()
        else:
            end=snapshot()
            out['outstanding_episodes_after_read']=len(outstanding(episodes))
            if not seeds:
                out['recovery_replay_status']='no_outstanding_episodes'
                out['journal_reconciliation_verified']=out['outstanding_episodes_after_read']==0 and complete is True
                evidence=dict(account=account,product_id=pid,fills=fills,positions=position_identity(end['positions']),
                              active_orders=end['active_orders'],outstanding_episodes=0)
                out['broker_evidence_digest']=hashlib.sha256(json.dumps(evidence,sort_keys=True,
                    separators=(',',':'),allow_nan=False).encode()).hexdigest()
        v=observe(end,"XAUTUSD",int(time.time()))
        out.update(position_state=v["position_state"],bracket_state=v["bracket_state"],
                   active_orders_complete=end["active_orders_complete"],
                   broker_snapshot_unchanged=(position_identity(start["positions"])==position_identity(end["positions"]) and start["active_orders"]==end["active_orders"]
                                             and start["active_orders_complete"]==end["active_orders_complete"]),
                   observed_at=int(time.time()))
        return out
