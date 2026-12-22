"""Configuration for the clean Gold demo runtime, independent of legacy strategies."""
from dataclasses import dataclass
from decimal import Decimal
from .normalization import number

@dataclass(frozen=True)
class RuntimeConfig:
    account_id:str
    product_id:int
    execution_frame:str="1m"
    risk_fraction:Decimal=Decimal("0.01")
    leverage:Decimal=Decimal("20")
    atr_multiplier:Decimal=Decimal("1.5")
    lot_step:Decimal=Decimal("1")
    min_lots:Decimal=Decimal("1")
    def __post_init__(self):
        if not isinstance(self.account_id,str) or not self.account_id.isdigit() or int(self.account_id)<=0:
            raise ValueError("Explicit demo account required")
        if type(self.product_id) is not int or self.product_id<=0:raise ValueError("Invalid product")
        if self.execution_frame not in ("1m","5m"):raise ValueError("Invalid execution frame")
        for k in ("risk_fraction","leverage","atr_multiplier","lot_step","min_lots"):
            object.__setattr__(self,k,number(getattr(self,k),True))
        if self.risk_fraction>1 or not 1<=self.leverage<=20:raise ValueError("Invalid risk or leverage")
        if self.min_lots%self.lot_step:raise ValueError("Invalid lot increment")
