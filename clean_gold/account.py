"""Read-only interface to the existing Gold broker; no order mutations."""
from decimal import Decimal
from urllib.parse import urlparse

class GoldAccount:
    def __init__(self, broker):
        self.broker = broker

    def product(self):
        row = self.broker.product("XAUTUSD")
        if not isinstance(row, dict) or row.get("symbol") != "XAUTUSD":
            raise ValueError("Unexpected Gold product")
        if type(row.get("id")) is not int or row["id"] <= 0:
            raise ValueError("Invalid product identifier")
        return row

    def observe(self):
        product = self.product()
        pid = product["id"]
        return {"product": product, "wallet": self.broker.wallet(),
                "positions": self.broker.positions(pid),
                "ticker": self.broker.ticker("XAUTUSD")}

    def order_observation(self, client_id):
        if not isinstance(client_id, str) or not client_id or len(client_id)>32:
            raise ValueError("Invalid client identifier")
        return self.broker.order(client_id)
