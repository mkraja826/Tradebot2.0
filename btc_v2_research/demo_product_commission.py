"""Expected product metadata from operator commissioning; not account authorization."""
from decimal import Decimal

EXPECTED_PRODUCT_ID = 84
EXPECTED_CONTRACT_SIZE = Decimal("0.001")
EXPECTED_TICK = Decimal("0.1")

def verify_product(row):
    if row.get("id") != EXPECTED_PRODUCT_ID or row.get("symbol") != "BTCUSD":
        raise ValueError("unexpected BTC product")
    if row.get("state") != "live" or row.get("trading_status") != "operational":
        raise ValueError("BTC product not operational")
    if row.get("contract_type") != "perpetual_futures":
        raise ValueError("unexpected contract type")
    if Decimal(str(row.get("contract_value"))) != EXPECTED_CONTRACT_SIZE:
        raise ValueError("contract size mismatch")
    if Decimal(str(row.get("tick_size"))) != EXPECTED_TICK:
        raise ValueError("tick mismatch")
    return {"product_id": EXPECTED_PRODUCT_ID, "contract_size": EXPECTED_CONTRACT_SIZE,
            "tick_size": EXPECTED_TICK, "execution_eligible": False}
