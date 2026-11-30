"""Commissioning-only account binding; parent relationship requires external verification."""
from dataclasses import dataclass
from btc_v2_research.demo_execution_contract import AccountIdentity,DEMO_HOST

def account_id(value):
    if isinstance(value,bool) or not isinstance(value,(str,int)):
        raise ValueError("invalid account identifier")
    value=str(value)
    if not value.isascii() or not value.isdecimal() or int(value)<=0:
        raise ValueError("invalid account identifier")
    return str(int(value))

@dataclass(frozen=True)
class Binding:
    btc_id: str
    parent_id: str
    gold_id: str
    endpoint: str=DEMO_HOST

    def __post_init__(self):
        ids=tuple(account_id(x) for x in (self.btc_id,self.parent_id,self.gold_id))
        if len(set(ids))!=3 or self.endpoint!=DEMO_HOST:
            raise ValueError("distinct demo account bindings required")
        for field,value in zip(("btc_id","parent_id","gold_id"),ids):
            object.__setattr__(self,field,value)

    def check_wallet(self,rows):
        if not isinstance(rows,list) or not rows:
            raise ValueError("wallet identity unavailable")
        ids={account_id(row["user_id"]) for row in rows}
        if ids!={self.btc_id}:
            raise ValueError("wallet account mismatch")
        # Parent membership is not proven by a wallet response.
        return {"wallet_identity_verified":True,"parent_membership_verified":False,
                "execution_eligible":False}
