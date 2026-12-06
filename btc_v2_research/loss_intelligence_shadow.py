"""Opt-in BTC V3.2 shadow adapter. Existing execution decisions are unchanged."""
import math
from decimal import Decimal
from btc_v2_research.intraday_signals import completed
from btc_v2_research.loss_intelligence_journal import LossIntelligenceJournal


def verified_shadow_protection(journal, snapshot, recovery):
    """Require receipt lineage as well as structural validity for V3.2.

    Do not interpret an observed external trigger as an acknowledged amendment.
    This check does not modify ownership or affect existing V3.1 management.
    """
    if (recovery.get("status") != "protected" or len(snapshot.get("positions", [])) != 1
            or len(snapshot.get("orders", [])) != 2 or journal.pending()):
        return False
    if not all(snapshot.get("identity", {}).get(k) is True for k in
               ("account_identity_verified", "parent_membership_verified", "gold_main_isolation_verified")):
        return False
    orders = snapshot["orders"]
    if {o.get("stop_order_type") for o in orders} != {"stop_loss_order", "take_profit_order"}:
        return False
    keys = ("id","product_id","product_symbol","client_order_id","side",
            "size","unfilled_size","reduce_only","stop_order_type","stop_trigger_method")
    try:
        for order in orders:
            old = journal.owned_order(order["id"])
            if old is None or any(old.get(k) != order.get(k) for k in keys):
                return False
            current, durable = Decimal(str(order["stop_price"])), Decimal(str(old["stop_price"]))
            if not current.is_finite() or not durable.is_finite() or current <= 0 or current != durable:
                return False
    except (ValueError, KeyError, TypeError, ArithmeticError):
        return False
    return True


class LossIntelligenceShadow:
    def __init__(self, journal):
        self.state = LossIntelligenceJournal(journal)

    def observe_position(self, *, snapshot, market, saved, protected, now):
        # Only newly engine-owned positions have a stable entry intent. Do not
        # claim lineage for adopted legacy positions or unresolved protections.
        if (not saved or not saved.get("entry_intent") or
                protected is not True or len(snapshot["positions"]) != 1):
            self.state.clear_stop()
            return {"status": "unverified_position", "execution_effect": "none"}
        ctx = market.get("context", {})
        p = snapshot["positions"][0]
        side = 1 if p["size"] > 0 else -1
        stops = [o for o in snapshot["orders"] if o["stop_order_type"] == "stop_loss_order"]
        if len(stops) != 1 or ctx.get("status") != "observed":
            self.state.clear_stop()
            return {"status": "missing_protection_or_market", "execution_effect": "none"}
        asof = ctx.get("asof")
        if (type(asof) not in (int, float) or not math.isfinite(asof) or
                not 0 <= now - asof <= 90):
            self.state.clear_stop()
            return {"status": "stale_market", "execution_effect": "none"}
        rows = completed(market.get("five", []), 300, asof)
        if len(rows) < 2 or rows[-1]["time"] + 300 > asof or asof - rows[-1]["time"] - 300 >= 300:
            self.state.clear_stop()
            return {"status": "missing_completed_candle", "execution_effect": "none"}
        checks = ctx.get("checks", {})
        try:
            close = float(rows[-1]["close"])
            level = float(checks["prior_low" if side == 1 else "prior_high"])
            if not all(math.isfinite(x) and x > 0 for x in (close, level)):
                raise ValueError("invalid_structure")
        except (KeyError, TypeError, ValueError):
            self.state.clear_stop()
            return {"status": "missing_structure", "execution_effect": "none"}
        flow = market.get("weighted", {}).get("features", {}).get("flow")
        flow_opposed = (side * flow <= -0.67 if type(flow) in (int, float) and
                        math.isfinite(flow) and -1 <= flow <= 1 else None)
        trend = ctx.get("hour_trend")
        # Completed five-minute bars, not repeated scans of the same bar, supply
        # independent confirmations. Age is measured from the bar close.
        bar_close = rows[-1]["time"] + 300
        return self.state.stop(position_id=saved["entry_intent"], side=side,
            entry=p["entry"], mark=snapshot["mark"], stop=stops[0]["stop_price"],
            atr=ctx.get("atr"), tick="0.1", now=int(now), asof=bar_close,
            structure_invalidated=side * (close-level) < 0,
            trend_opposed=trend == -side if trend in (-1, 0, 1) else None,
            flow_opposed=flow_opposed, protection_verified=True,
            structure_stop=level, max_age=390, max_gap=300)

    def observe_entry(self, *, sizing, mark, stop, contract_value, taker_fee, slippage_fraction):
        """Research estimate using authenticated inputs and initial bracket."""
        try:
            m, sl, c, fee, slip = (Decimal(str(x)) for x in
                                   (mark, stop, contract_value, taker_fee, slippage_fraction))
            if not all(x.is_finite() for x in (m, sl, c, fee, slip)):
                raise ValueError("invalid_cost_inputs")
            if min(m, sl, c) <= 0 or m == sl or min(fee, slip) < 0:
                raise ValueError("invalid_cost_inputs")
            cost = c * (abs(m-sl) + (m+sl)*fee + m*slip)
            quantity = sizing["quantity"]
            return self.state.size(baseline_quantity=quantity,
                risk_per_contract_usd=cost, baseline_risk_budget_usd=cost*quantity)
        except (ValueError, KeyError, TypeError, ArithmeticError):
            return {"status": "invalid_cost_inputs", "execution_effect": "none"}
