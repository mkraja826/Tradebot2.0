"""Authenticated USD settlement and conservative 20x contract sizing with explicit allocation tiers."""
from decimal import Decimal, ROUND_FLOOR
from btc_v2_research.demo_schema import number
from btc_v2_research.demo_product_commission import verify_product


ALLOCATION_TIERS = tuple(Decimal(x) for x in ("0.05", "0.10", "0.15", "0.20"))


def capital(*, binding, wallet, product, leverage, mark, allocation="0.20"):
    allocation = number(allocation)
    if allocation not in ALLOCATION_TIERS:
        raise ValueError("unsupported_allocation_tier")
    verify_product(product)
    binding.check_wallet(wallet["result"])
    if (product.get("settling_asset", {}).get("symbol") != "USD"
            or product.get("quoting_asset", {}).get("symbol") != "USD"
            or product.get("contract_unit_currency") != "BTC"
            or product.get("notional_type") != "vanilla"
            or product.get("is_quanto") is not False):
        raise ValueError("unsupported_settlement_or_contract")
    if leverage.get("product_id") != 84 or number(leverage["leverage"]) != 20:
        raise ValueError("fixed_20x_required")
    usd = [r for r in wallet["result"] if r.get("asset_symbol") == "USD"]
    if len(usd) != 1:
        raise ValueError("unique_usd_wallet_required")
    equity = number(wallet["meta"]["net_equity"])
    available = number(usd[0]["available_balance"])
    price, multiplier = number(mark), number(product["contract_value"])
    fee = number(product["taker_commission_rate"])
    base_rate = number(product["initial_margin"]) / 100
    scaling = number(product.get("initial_margin_scaling_factor", "0")) / 100
    threshold = number(product.get("max_leverage_notional", "0"))
    if min(equity, price, multiplier) <= 0 or min(available, fee, base_rate, scaling, threshold) < 0:
        raise ValueError("invalid_margin_inputs")
    budget = equity * allocation
    per_contract = price * multiplier
    def margin(quantity):
        exposure = per_contract * quantity
        return exposure * max(Decimal(1)/20, base_rate + scaling*max(0, exposure-threshold))
    # Reserve round-trip taker fees. Never spend the full available balance.
    high = int((min(budget, available)/(per_contract/20)).to_integral_value(rounding=ROUND_FLOOR))
    limit = number(product["position_size_limit"])
    if limit <= 0 or limit != limit.to_integral_value():
        raise ValueError("invalid_position_limit")
    high = min(high, int(limit))
    low = 0
    while low < high:
        middle = (low+high+1)//2
        required = margin(middle)
        if required <= budget and required+2*fee*per_contract*middle <= available:
            low = middle
        else:
            high = middle-1
    return dict(quantity=low, equity_usd=str(equity), available_usd=str(available),
                margin_budget_usd=str(budget), required_margin_usd=str(margin(low)),
                leverage=20, allocation=format(allocation, ".2f"), settlement="USD", lot_size=1,
                entry_sizing_verified=low > 0)
