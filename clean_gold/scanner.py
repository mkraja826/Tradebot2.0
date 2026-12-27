from datetime import timezone
"""Read-only runtime signal scanner; never submits orders."""
from datetime import timedelta
from .engine import preview
from .intent import build_intent
from .strategy import NY

class Scanner:
    def __init__(self,config,market,reader,ledger):
        self.config=config;self.market=market;self.reader=reader;self.ledger=ledger
    def scan(self,bar_open,bar_close):
        c=self.config
        if bar_open.tzinfo is None or bar_close.tzinfo is None:
            raise ValueError("Aware timestamps required")
        if bar_close-bar_open!=timedelta(minutes=int(c.execution_frame[:-1])):
            raise ValueError("Execution timeframe mismatch")
        day=bar_close.astimezone(NY).date()
        if self.ledger.get("cg-"+bar_close.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")):
            return {"status":"daily_order_exists","execution_effect":"none"}
        s=self.reader.snapshot(leverage=c.leverage,lot_step=c.lot_step,min_lots=c.min_lots)
        frames=self.market.frames(bar_open)
        p=preview(frames=frames,bar_open=bar_open,bar_close=bar_close,last_trade_date=None,
            flat=s.flat,equity=s.equity,available_margin=s.available_margin,reference_price=s.mark,
            contract_size=s.contract_size,lot_step=s.lot_step,min_lots=s.min_lots,
            risk_fraction=c.risk_fraction,leverage=c.leverage,atr_multiplier=float(c.atr_multiplier))
        if p["status"]!="preview":return p
        return build_intent(ny_date=day,bar_close=bar_close,product_id=s.product_id,side=p["side"],reference_price=s.mark,
            atr=p["atr"],tick_size=s.tick_size,equity=s.equity,available_margin=s.available_margin,
            contract_size=s.contract_size,lot_step=s.lot_step,min_lots=s.min_lots,
            risk_fraction=c.risk_fraction,leverage=c.leverage,atr_multiplier=c.atr_multiplier)
