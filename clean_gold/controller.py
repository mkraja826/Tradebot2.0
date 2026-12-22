"""Single-cycle offline autonomous simulation controller."""
from .engine import preview
from .intent import build_intent
from .strategy import NY

class Controller:
    def __init__(self,ledger):
        self.ledger=ledger

    def on_bar(self,*,bar,frames,equity,available_margin,product_id,
               contract_size,lot_step,min_lots,tick_size,risk_fraction=.01,
               leverage=20,atr_multiplier=1.5,fee_rate=.0005):
        if bar.open_time.tzinfo is None or bar.close_time.tzinfo is None or bar.open_time>=bar.close_time:
            raise ValueError("Invalid bar timestamps")
        pending=self.ledger.pending()
        if pending is not None:
            if bar.open_time<pending[0]:
                return {"status":"pending"}
            self.ledger.consume(bar.open_time,bar.open)
        active=self.ledger.active()
        if active:
            return {"status":"position_open","position":active}
        day=bar.close_time.astimezone(NY).date()
        if self.ledger.traded_day(day):return {"status":"daily_limit"}
        d=preview(frames=frames,bar_open=bar.open_time,bar_close=bar.close_time,
                  last_trade_date=None,flat=True,equity=equity,available_margin=available_margin,
                  reference_price=bar.close,contract_size=contract_size,lot_step=lot_step,min_lots=min_lots,
                  risk_fraction=risk_fraction,leverage=leverage,atr_multiplier=atr_multiplier,fee_rate=fee_rate)
        if d["status"]!="preview":return d
        intent=build_intent(ny_date=bar.close_time.astimezone(NY).date(),product_id=product_id,
                            side=d["side"],reference_price=bar.close,atr=d["atr"],tick_size=tick_size,
                            equity=equity,available_margin=available_margin,contract_size=contract_size,
                            lot_step=lot_step,min_lots=min_lots,risk_fraction=risk_fraction,
                            leverage=leverage,atr_multiplier=atr_multiplier,fee_rate=fee_rate)
        if intent["status"]=="planned" and not self.ledger.reserve(bar.close_time,intent):
            return {"status":"already_reserved"}
        return intent

    def on_price(self,price):
        return self.ledger.observe(price)
