"""Gold V4.2: confirmed Volumatic/MTF agreement and emergency-only exit."""
from datetime import timedelta, timezone
from .indicators import confirmed, snapshot
from .strategy import direction, NY
from .scanner import Scanner
from .engine import preview
from .intent import build_intent

STRATEGY = "ema_multiframe_volumatic_v42"

def volumatic(candles, cutoff, length=40):
    rows = confirmed(candles, cutoff)
    if len(rows) < length + 5:
        return None
    if not timedelta(0) <= cutoff - rows[-1].close_time < timedelta(minutes=5):
        return None
    if rows[-1].close_time - rows[-2].close_time != timedelta(minutes=5):
        return None
    values = [r.close for r in rows]
    alpha = 2 / (length + 1)
    fast, smooth, states = values[0], None, []
    for i, value in enumerate(values):
        if i:
            fast = alpha * value + (1-alpha) * fast
        if i < 3:
            continue
        swma = (values[i-3] + 2*values[i-2] + 2*values[i-1] + value)/6
        if smooth is None:
            smooth = swma
            continue
        states.append("long" if smooth < fast else "short")
        smooth = alpha * swma + (1-alpha)*smooth
    current = states[-1]
    fresh = rows[-1].close_time == cutoff and states[-2] != current
    return current, current if fresh else None

def classify(frames, candles, bar_open, bar_close, signed_size):
    data = snapshot(frames, bar_open)
    v = volumatic(candles, bar_close)
    if data is None or v is None:
        return "data_unavailable", None
    # Neutral is valid only if all three native HTFs are confirmed and current.
    for frame, minutes in (("15m",15),("1h",60),("4h",240)):
        rows = confirmed(frames[frame], bar_open)
        if not timedelta(0) <= bar_open - rows[-1].close_time < timedelta(minutes=minutes):
            return "data_unavailable", None
    mtf = direction(data[0])
    trend, marker = v
    if signed_size:
        held = "long" if signed_size > 0 else "short"
        if trend != held and mtf != held:
            return "emergency_exit_ready", held
        return "hold", None
    if marker is not None and mtf == marker:
        return "entry_agreement", marker
    return "no_agreement", None

class V42Scanner(Scanner):
    def scan(self, bar_open, bar_close):
        c = self.config
        if bar_open.tzinfo is None or bar_close.tzinfo is None:
            raise ValueError("Aware timestamps required")
        if bar_close-bar_open != timedelta(minutes=int(c.execution_frame[:-1])):
            raise ValueError("Execution timeframe mismatch")
        s = self.reader.snapshot(leverage=c.leverage, lot_step=c.lot_step, min_lots=c.min_lots)
        frames = self.market.frames(bar_open)
        bars = self.market.candles("5m", bar_close, count=250)
        status, side = classify(frames, bars, bar_open, bar_close, s.signed_size)
        if status == "emergency_exit_ready":
            return dict(status=status, signed_size=s.signed_size, product_id=s.product_id,
                        strategy=STRATEGY, bar_close=bar_close.isoformat(), execution_effect="none")
        if status != "entry_agreement":
            return dict(status=status, execution_effect="none")
        cid = "cg-" + bar_close.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")
        if self.ledger.get(cid):
            return dict(status="daily_order_exists", execution_effect="none")
        p = preview(frames=frames,bar_open=bar_open,bar_close=bar_close,last_trade_date=None,
            flat=s.flat,equity=s.equity,available_margin=s.available_margin,reference_price=s.mark,
            contract_size=s.contract_size,lot_step=s.lot_step,min_lots=s.min_lots,
            risk_fraction=c.risk_fraction,leverage=c.leverage,atr_multiplier=float(c.atr_multiplier))
        if p["status"] != "preview" or p["side"] != side:
            return p if p["status"] != "preview" else dict(status="direction_mismatch",execution_effect="none")
        intent = build_intent(ny_date=bar_close.astimezone(NY).date(),bar_close=bar_close,
            product_id=s.product_id,side=side,reference_price=s.mark,atr=p["atr"],
            tick_size=s.tick_size,equity=s.equity,available_margin=s.available_margin,
            contract_size=s.contract_size,lot_step=s.lot_step,min_lots=s.min_lots,
            risk_fraction=c.risk_fraction,leverage=c.leverage,atr_multiplier=c.atr_multiplier)
        intent["strategy"] = STRATEGY
        return intent
