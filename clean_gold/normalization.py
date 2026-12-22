"""Normalize supplied demo observations without network or execution effects."""
from dataclasses import dataclass
from decimal import Decimal

def number(value,positive=False):
    if isinstance(value,bool):raise ValueError("Invalid numeric value")
    d=Decimal(str(value))
    if not d.is_finite() or d<0 or (positive and d==0):
        raise ValueError("Invalid numeric value")
    return d

@dataclass(frozen=True)
class AccountSnapshot:
    account_id:str
    product_id:int
    equity:Decimal
    available_margin:Decimal
    mark:Decimal
    tick_size:Decimal
    contract_size:Decimal
    lot_step:Decimal
    min_lots:Decimal
    signed_size:int
    leverage:Decimal

    @property
    def flat(self):return self.signed_size==0

def normalize(*,environment,expected_account_id,account_id,product_id,symbol,
              equity,available_margin,mark,tick_size,contract_size,lot_step,
              min_lots,signed_size,leverage):
    """Inputs are explicitly mapped observations, not raw venue JSON."""
    if environment!="delta_india_demo" or symbol!="XAUTUSD":
        raise ValueError("Unexpected environment or symbol")
    if not isinstance(account_id,str) or not account_id.isdigit() or int(account_id)<=0 or account_id!=expected_account_id:
        raise ValueError("Unexpected account")
    if type(product_id) is not int or product_id<=0 or type(signed_size) is not int:
        raise ValueError("Invalid product or position")
    e=number(equity);a=number(available_margin);l=number(leverage,True)
    if a>e or not 1<=l<=20:raise ValueError("Invalid margin or leverage")
    return AccountSnapshot(account_id,product_id,e,a,number(mark,True),
        number(tick_size,True),number(contract_size,True),number(lot_step,True),
        number(min_lots,True),signed_size,l)
