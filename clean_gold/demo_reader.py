"""Read-only authenticated demo transport adapter; no mutation methods."""
from .delta_mapping import map_observation

class DemoReader:
    def __init__(self,broker,*,account_id,product_id):
        from recover_trading.broker import DeltaDemo,DEMO_API
        if type(broker) is not DeltaDemo or DEMO_API!="https://cdn-ind.testnet.deltaex.org":
            raise ValueError("Existing Delta India demo client required")
        self._broker=broker
        self.account_id=account_id
        self.product_id=product_id
    def snapshot(self,*,leverage,lot_step,min_lots):
        b=self._broker
        return map_observation(wallet=b.wallet(),product=b.product("XAUTUSD"),
            positions=b.positions(self.product_id),ticker=b.ticker("XAUTUSD"),
            expected_account_id=self.account_id,expected_product_id=self.product_id,
            leverage=leverage,lot_step=lot_step,min_lots=min_lots,environment="delta_india_demo")
    def lookup(self,cid):
        if not isinstance(cid,str) or len(cid)!=11 or not cid.startswith("cg-") or not cid[3:].isdigit():
            raise ValueError("Invalid clean Gold client ID")
        row=self._broker.order(cid)
        if row.get("client_order_id")!=cid or row.get("product_id")!=self.product_id:
            raise ValueError("Order identity mismatch")
        return row
