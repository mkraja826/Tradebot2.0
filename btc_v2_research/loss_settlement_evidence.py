"""Validate observed Delta demo metadata before settlement enrollment.

Observed matching metadata is not proof of posting finality. Funding carries
product identity but no position ID; attribution requires a verified holding
interval and an independently commissioned effective-time rule.
"""
from decimal import Decimal
from btc_v2_research.demo_broker_journal import stamp
from btc_v2_research.loss_settlement import money, wallet_identity


def audit_episode_metadata(*, account_id, episode, fills, wallet_window,
                           holding_interval_verified, funding_effective_time=None):
    """Pure read-only audit. Never issues a finality or authorization assertion.

    Supports one linear BTC episode, one entry order, one or more exit fills.
    Wallet commission rows must match each fill by the actual demo fill_uuid.
    Cashflow metadata is independently recomputed, including signed quantity.
    Funding effective time is a trusted provider-specific mapping, not the
    wallet creation timestamp by assumption.
    """
    def withheld(reason):
        return dict(status="withheld",reason=reason,execution_effect="none")
    try:
        if (not account_id or episode["account_id"]!=account_id or
                wallet_window["account_id"]!=account_id or wallet_window["complete"] is not True or
                episode["symbol"]!="BTCUSD" or holding_interval_verified is not True):
            return withheld("scope_or_holding_interval_unverified")
        start,end=episode["start_us"],episode["end_us"]
        if not wallet_window["start_us"]<=start<end<=wallet_window["end_us"]:
            return withheld("wallet_window_incomplete")
        if episode["side"] not in ("buy","sell"):
            return withheld("invalid_side")
        sign=1 if episode["side"]=="buy" else -1
        entry,exits=[],[]
        by_id={}
        for f in fills:
            if (not isinstance(f["id"],str) or not f["id"] or f["id"] in by_id or
                    f["symbol"]!="BTCUSD" or f["product_id"]!=84 or f["settlement"]!="USD" or
                    not start<f["filled_at_us"]<end or type(f["quantity"]) is not int or
                    f["quantity"]<=0 or money(f["price"])<=0 or money(f["commission_usd"])<0):
                return withheld("invalid_fill_scope")
            by_id[f["id"]]=f
            if f["order_id"]==episode["entry_order_id"] and f["side"]==episode["side"]:
                entry.append(f)
            elif f["order_id"] in episode["exit_order_ids"] and f["side"]!=episode["side"] and f["side"] in ("buy","sell"):
                exits.append(f)
            else:
                return withheld("unattributed_fill")
        if not entry or not exits or max(f["filled_at_us"] for f in entry)>=min(f["filled_at_us"] for f in exits):
            return withheld("unsupported_fill_sequence")
        q=sum(f["quantity"] for f in entry)
        if sum(f["quantity"] for f in exits)!=q:
            return withheld("episode_not_fully_closed")
        first=min(f["filled_at_us"] for f in entry)
        last=max(f["filled_at_us"] for f in exits)
        entry_value=sum(money(f["price"])*f["quantity"] for f in entry)
        exit_value=sum(money(f["price"])*f["quantity"] for f in exits)
        gross=(exit_value-entry_value)*sign*Decimal("0.001")
        matched=set();seen=set();cash_qty=Decimal(0);cash_entry=Decimal(0)
        cash_exit=Decimal(0);cashflow=Decimal(0);funding=Decimal(0);funding_count=0
        for row in wallet_window["rows"]:
            identity=wallet_identity(row)
            ts=stamp(row["created_at"])
            if (identity in seen or row["asset_id"]!=wallet_window["asset_id"] or
                    str(row.get("user_id"))!=account_id or
                    not wallet_window["start_us"]<=ts<=wallet_window["end_us"]):
                return withheld("wallet_identity_or_coverage")
            seen.add(identity)
            if not start<=ts<=end:
                continue
            if ts in (start,end) or row["product_id"]!=84:
                return withheld("ambiguous_or_foreign_wallet_row")
            meta=row["meta_data"]
            if meta["product_symbol"]!="BTCUSD":
                return withheld("wallet_product_mismatch")
            amount=money(row["amount"])
            kind=row["transaction_type"]
            if kind=="commission":
                fid=str(meta["fill_uuid"])
                if (fid not in by_id or fid in matched or
                        amount!=-money(by_id[fid]["commission_usd"]) or
                        abs(money(meta["amount_without_gst"])+money(meta["gst"]))!=abs(amount)):
                    return withheld("commission_metadata_mismatch")
                matched.add(fid)
            elif kind=="cashflow":
                size=money(meta["position_size"])
                ep,xp=money(meta["entry_price"]),money(meta["exit_price"])
                if size*sign<=0 or size!=size.to_integral_value() or min(ep,xp)<=0 or (xp-ep)*size*Decimal("0.001")!=amount:
                    return withheld("cashflow_metadata_mismatch")
                cash_qty+=abs(size);cash_entry+=ep*abs(size);cash_exit+=xp*abs(size);cashflow+=amount
            elif kind=="funding":
                if funding_effective_time is None:
                    return withheld("funding_effective_time_uncommissioned")
                effective=funding_effective_time(row)
                # Never attribute a boundary or future funding observation by guess.
                if type(effective) is not int or not first<effective<last or effective>ts:
                    return withheld("funding_holding_interval_mismatch")
                funding+=amount;funding_count+=1
            else:
                return withheld("unsupported_wallet_transaction")
        if matched!=set(by_id) or cash_qty!=q or cash_entry!=entry_value or cash_exit!=exit_value or cashflow!=gross:
            return withheld("wallet_fill_reconciliation_mismatch")
        return dict(status="observed_metadata_match",commission_count=len(matched),
                    gross_pnl=str(gross),funding=str(funding),funding_count=funding_count,
                    posting_finality_verified=False,execution_effect="none")
    except (ValueError,KeyError,TypeError,ArithmeticError,AttributeError):
        return withheld("invalid_or_incomplete_metadata")


class AuditedSettlementSource:
    """Adapter for a commissioned, trusted finality/episode provider.

    This wrapper checks actual metadata before letting the existing runtime
    enroll a batch. It never manufactures finality from observed rows or a
    fixed delay. Provider commissioning and bootstrapping remain separate.
    """
    def __init__(self, *, provider, funding_effective_time=None, funding_cycle_audit=None):
        self.provider=provider
        self.funding_effective_time=funding_effective_time
        self.funding_cycle_audit=funding_cycle_audit

    def __call__(self, **scope):
        withheld=dict(**scope,complete_final_coverage=False,episodes=[])
        try:
            if self.provider is None:
                return withheld
            result=self.provider(**scope)
            if (any(result.get(k)!=v for k,v in scope.items()) or
                    result.get("complete_final_coverage") is not True or
                    not isinstance(result.get("episodes"),list) or len(result["episodes"])>100):
                return withheld
            for item in result["episodes"]:
                args=item["settlement"]
                if (args["account_id"]!=scope["account_id"] or
                        args.get("posting_finality_verified") is not True or
                        args.get("flat_before_verified") is not True or
                        args.get("flat_after_verified") is not True or
                        args.get("ownership_verified") is not True or
                        args.get("broker_window_complete") is not True or
                        args.get("ledger_semantics_verified") is not True):
                    return withheld
                audit=audit_episode_metadata(account_id=args["account_id"],
                    episode=args["episode"],fills=args["fills"],wallet_window=args["wallet_window"],
                    holding_interval_verified=True,funding_effective_time=self.funding_effective_time)
                if audit.get("status")!="observed_metadata_match":
                    return withheld
                # A commissioned cycle audit must independently establish that
                # expected funding observations are accounted for. A missing
                # row cannot silently count as zero funding.
                if self.funding_cycle_audit is None or self.funding_cycle_audit(
                        episode=args["episode"],fills=args["fills"],
                        wallet_window=args["wallet_window"]) is not True:
                    return withheld
            return result
        except Exception:
            return withheld
