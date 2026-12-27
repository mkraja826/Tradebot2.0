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
            positions=b.margined_positions(self.product_id),ticker=b.ticker("XAUTUSD"),
            expected_account_id=self.account_id,expected_product_id=self.product_id,
            leverage=leverage,lot_step=lot_step,min_lots=min_lots,environment="delta_india_demo")
    def lookup(self,cid):
        if not isinstance(cid,str) or len(cid) not in (11,17) or not cid.startswith("cg-") or not cid[3:].isdigit():
            raise ValueError("Invalid clean Gold client ID")
        row=self._broker.order(cid)
        if row.get("client_order_id")!=cid or row.get("product_id")!=self.product_id:
            raise ValueError("Order identity mismatch")
        return row

    def position_observation(self):
        """Read current product-scoped position evidence."""
        return {
            "position": self._broker.positions(
                self.product_id
            ),
            "margined_positions":
                self._broker.margined_positions(
                    self.product_id
                ),
        }

    def active_order_observation(self, after=None):
        """Read one page of product-scoped active orders."""
        return self._broker.active_orders_page(
            self.product_id, after=after
        )

    def fill_observation(self, after=None, start_time_us=None):
        """Read one page of product-scoped fill history."""
        return self._broker.fills_page(
            self.product_id,
            after=after,
            start_time_us=start_time_us
        )

    def complete_order_observation(self):
        """Collect all active order pages for reporting."""
        from .pagination import collect_pages

        return collect_pages(
            self.active_order_observation
        )

    def complete_fill_observation(self, start_time_us=None):
        """Collect paginated fill history for reporting."""
        from .pagination import collect_pages

        return collect_pages(
            lambda after: self.fill_observation(
                after=after,
                start_time_us=start_time_us
            )
        )
