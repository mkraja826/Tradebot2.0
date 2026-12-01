"""Authenticated BTC-only fill/order journal. Read-only broker access, no writer.

Incremental, overlapping bounded windows survive outages and late observations.
Only complete pages advance the durable watermark. A worker catching up from a
long outage remains ineligible for transmission until its journal is current.
"""
import re
import time
from datetime import datetime
from btc_v2_research.demo_schema import number
from btc_v2_research.demo_commission_service import check_evidence


def order_id(value):
    if isinstance(value,bool) or not re.fullmatch(r"[1-9][0-9]{0,19}",str(value)):
        raise ValueError("invalid_broker_order_id")
    return int(value)


def stamp(value):
    if isinstance(value,str) and "T" in value:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        if parsed.tzinfo is None:raise ValueError("broker_timestamp_timezone_required")
        return int(parsed.timestamp()*1_000_000)
    parsed=number(value)
    if parsed<=0 or parsed!=parsed.to_integral_value():raise ValueError("invalid_broker_timestamp")
    return int(parsed)


def scope(row, account):
    if (row.get("product_id")!=84 or row.get("product_symbol","BTCUSD")!="BTCUSD"
            or "user_id" in row and str(row["user_id"])!=account):
        raise ValueError("broker_journal_scope_mismatch")


def fill_record(row, account):
    scope(row,account)
    fid=str(row["id"])
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",fid):raise ValueError("invalid_fill_id")
    quantity,price=number(row["size"]),number(row["price"])
    if quantity<=0 or quantity!=quantity.to_integral_value() or price<=0 or row["side"] not in ("buy","sell"):
        raise ValueError("invalid_fill_economics")
    if row.get("settling_asset_symbol")!="USD":raise ValueError("unverified_fill_settlement")
    return dict(id=fid,order_id=order_id(row["order_id"]),product_id=84,symbol="BTCUSD",side=row["side"],
                quantity=int(quantity),price=str(price),commission_usd=str(number(row["commission"])),
                filled_at_us=stamp(row["created_at"]),settlement="USD")


def order_record(row, account):
    scope(row,account)
    if row.get("side") not in ("buy","sell") or type(row.get("reduce_only")) is not bool:
        raise ValueError("invalid_broker_order")
    size,remaining=number(row["size"]),number(row["unfilled_size"])
    if size<=0 or size!=size.to_integral_value() or remaining!=remaining.to_integral_value() or not 0<=remaining<=size:
        raise ValueError("invalid_broker_order_size")
    return dict(id=order_id(row["id"]),product_id=84,symbol="BTCUSD",side=row["side"],quantity=int(size),
                unfilled=int(remaining),state=row["state"],reduce_only=row["reduce_only"],
                kind=row.get("stop_order_type"),stop=row.get("stop_price"),
                average_fill=row.get("average_fill_price"),created_at_us=stamp(row["created_at"]))


class BrokerJournal:
    def __init__(self,journal,transport,evidence,*,clock=time.time,identity_authorization=None):
        if journal.account!=evidence.get('btc_id'):raise ValueError('broker_journal_account_mismatch')
        self.journal,self.transport,self.evidence,self.clock=journal,transport,evidence,clock
        self.identity_authorization=identity_authorization

    def ready(self):
        state=self.journal.state("broker_history")
        return bool(state and state.get("complete") is True and
                    0<=int(self.clock()*1_000_000)-state["through_us"]<=90_000_000)

    def sync(self):
        # Verify the configured BTC credential identity before observing fills.
        wallet=self.transport.get("/v2/wallet/balances")
        check_evidence(self.evidence,wallet,now=self.clock(),identity_authorization=self.identity_authorization)
        now=int(self.clock()*1_000_000);prior=self.journal.state("broker_history")
        start=max(1,(prior["through_us"]-300_000_000) if prior else now-86_400_000_000)
        end=min(now,start+86_400_000_000)
        params=dict(product_ids="84",start_time=start,end_time=end)
        raw_fills=self.transport.pages("/v2/fills",params)
        raw_orders=self.transport.pages("/v2/orders/history",params)
        fills=[fill_record(row,self.journal.account) for row in raw_fills]
        orders={r["id"]:r for r in (order_record(row,self.journal.account) for row in raw_orders)}
        for fill in fills:
            if not start<=fill["filled_at_us"]<=end:raise ValueError("fill_outside_requested_window")
            # Order-history filters creation time, not closing time. Re-read the
            # exact order for every new fill, including long-lived protective SL.
            if not self.journal.has_broker_fill(fill["id"]):
                row=order_record(self.transport.get('/v2/orders/'+str(fill["order_id"])),self.journal.account)
                if row["id"]!=fill["order_id"] or row["side"]!=fill["side"]:
                    raise ValueError("fill_order_link_mismatch")
                orders[row["id"]]=row
        self.journal.record_broker_observations(list(orders.values()),fills,
            dict(complete=True,through_us=end,observed_at=int(self.clock()),account_verified=True,
                 collection_started_us=prior.get('collection_started_us',start) if prior else start))
        return dict(status="observed",current=self.ready(),order_count=len(orders),fill_count=len(fills),
                    through_us=end,execution_effect="read_only_broker_observation")
