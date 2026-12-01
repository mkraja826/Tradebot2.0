"""Offline commissioning gateway. No network transmission."""
from btc_v2_research.demo_execution_contract import verify_identity,DEMO_HOST
from btc_v2_research.demo_write_transport import prepare_order,prepare_protection,prepare_amend,prepare_cancel

class DemoGateway:
    def __init__(self,*,key,secret,binding,identity,product_id,clock):
        verify_identity(identity,binding.btc_id,binding.parent_id,DEMO_HOST)
        if type(product_id) is not int or product_id<=0:
            raise ValueError("invalid commissioned product identifier")
        self._key,self._secret=key,secret
        self._binding,self._identity=binding,identity
        self._product_id,self._clock=product_id,clock

    def prepare(self,action,*,wallet_rows,**fields):
        self._binding.check_wallet(wallet_rows)
        verify_identity(self._identity,self._binding.btc_id,self._binding.parent_id,DEMO_HOST)
        builders={"entry":prepare_order,"exit":prepare_order,"protect":prepare_protection,
                  "amend":prepare_amend,"cancel":prepare_cancel}
        if action not in builders:
            raise ValueError("unknown execution action")
        common=dict(key=self._key,secret=self._secret,timestamp=int(self._clock()),
                    product_id=self._product_id,verified_product_id=self._product_id)
        if set(fields)&set(common) or "reduce_only" in fields:
            raise ValueError("reserved gateway fields")
        if action in ("entry","exit"):
            fields["reduce_only"]=action=="exit"
        return builders[action](**common,**fields)
