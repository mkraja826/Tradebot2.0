"""Partial concrete snapshot mapping; no inferred parent identity or currency conversion."""
from btc_v2_research.demo_product_commission import verify_product
from btc_v2_research.demo_schema import positions, orders

def map_snapshot(*, binding, wallet_rows, product_rows, position_rows, order_rows):
    wallet=binding.check_wallet(wallet_rows)
    if not isinstance(product_rows,list):
        raise ValueError("invalid product snapshot")
    products={}
    btc=[]
    for row in product_rows:
        pid=str(row["id"])
        if pid in products:
            raise ValueError("duplicate product")
        products[pid]=row["symbol"]
        if row["symbol"]=="BTCUSD":
            btc.append(row)
    if len(btc)!=1:
        raise ValueError("ambiguous BTC product")
    product=verify_product(btc[0])
    p=positions(position_rows,products)
    o=orders(order_rows,products)
    return dict(wallet=wallet,product=product,positions=p,orders=o,
                execution_eligible=False)


def collect_snapshot(*, transport, binding):
    """Retrieve complete snapshots; fail on any unavailable or invalid response."""
    wallet=transport.get("/v2/wallet/balances")
    binding.check_wallet(wallet)
    products=transport.pages("/v2/products")
    position_rows=transport.get("/v2/positions")
    order_rows=transport.pages("/v2/orders", {"state":"open,pending"})
    return map_snapshot(binding=binding,wallet_rows=wallet,product_rows=products,
                        position_rows=position_rows,order_rows=order_rows)
