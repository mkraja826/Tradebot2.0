"""Read-only snapshot provider. Venue schema adapter must be independently verified."""
from btc_v2_research.demo_execution_contract import DEMO_HOST,verify_identity
from btc_v2_research.demo_market_context import market_context

class DemoProvider:
    def __init__(self,transport,mapper,market,journal,expected_id,expected_parent):
        self.transport,self.mapper,self.market,self.journal=transport,mapper,market,journal
        self.expected_id,self.expected_parent=expected_id,expected_parent
        if journal.account!=expected_id:
            raise ValueError("journal account mismatch")
    def __call__(self):
        identity=self.mapper.identity(self.transport.get("/v2/profile"))
        verify_identity(identity,self.expected_id,self.expected_parent,DEMO_HOST)
        product=self.mapper.product(self.transport.pages("/v2/products"),"BTCUSD")
        equity=self.mapper.equity(self.transport.get("/v2/wallet/balances"),product)
        positions=self.mapper.positions(self.transport.get("/v2/positions"))
        orders=self.mapper.orders(self.transport.pages("/v2/orders",{"state":"open,pending"}))
        data=self.market()
        context=market_context(**data["observations"])
        snapshot=dict(identity=identity,expected_id=self.expected_id,expected_parent=self.expected_parent,
                      endpoint=DEMO_HOST,product=product,equity=equity,price=data["price"],
                      positions=positions,orders=orders)
        return dict(snapshot=snapshot,owned_ids=self.journal.owned_ids(),pending=self.journal.pending(),
                    context=context["context"],weighted=context["weighted"],protection=data.get("protection"))
