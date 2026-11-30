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
