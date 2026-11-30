"""Execution boundary contract; no network calls or order submission."""
from dataclasses import dataclass
from decimal import Decimal

DEMO_HOST="https://cdn-ind.testnet.deltaex.org"
SYMBOL="BTCUSD"
LEVERAGE=20
ALLOCATION=Decimal("0.20")

@dataclass(frozen=True)
class AccountIdentity:
    account_id: str
    parent_account_id: str
    environment: str

def verify_identity(identity, expected_id, expected_parent, endpoint):
    if endpoint!=DEMO_HOST or not expected_id or not expected_parent:
        raise ValueError("demo endpoint and explicit account binding required")
    if expected_id==expected_parent:
        raise ValueError("main account prohibited")
    if (identity.environment!="demo" or identity.account_id!=expected_id
            or identity.parent_account_id!=expected_parent):
        raise ValueError("BTC demo subaccount identity mismatch")

def size_contracts(equity,price,contract_value,lot_size):
    equity,price,contract_value,lot_size=map(lambda x:Decimal(str(x)),(equity,price,contract_value,lot_size))
    if not all(x.is_finite() and x>0 for x in (equity,price,contract_value,lot_size)):
        raise ValueError("invalid sizing inputs")
    # Linear contracts only; contract_value must be verified BTC per contract.
    budget=equity*ALLOCATION*LEVERAGE
    quantity=(budget/(price*contract_value*lot_size)).to_integral_value(rounding="ROUND_FLOOR")*lot_size
    if quantity<=0:
        raise ValueError("below minimum lot")
    return quantity
