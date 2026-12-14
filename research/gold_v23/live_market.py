"""Read-only operational market adapter using the existing demo client.

No credential construction, trade submission or account configuration. Candle
volume never substitutes for complete trade prints. Gaps return a retryable
observation warning; structurally valid volatility has no rejection threshold.
"""
from dataclasses import dataclass
from math import isfinite
import time
from .broker_observation import number, integer, warn
from .historical_backtest import Bar, valid_bar
from .execution_contract import Scope
from .legacy_demo_transport import DEMO_ENDPOINT

@dataclass(frozen=True)
class Frame:
    bars: tuple
    boundary: int
    observed_at: int
    warnings: tuple=()
    source: str="delta_india_demo:/v2/history/candles"
    trade_tape_complete: bool=False
    execution_effect: str="none"

class LiveMarket:
    def __init__(self, broker, scope, *, clock=time.time, tape=None):
        self.broker, self.scope, self.clock=broker, scope, clock
        self._check()
        if tape is not None:
            from .live_tape import Tape
            if not isinstance(tape,Tape) or tape.scope!=scope:raise ValueError("tape_scope_mismatch")
        self.tape=tape
    def _check(self):
        from recover_trading.broker import DeltaDemo, DEMO_API
        if type(self.broker) is not DeltaDemo or DEMO_API!=DEMO_ENDPOINT or not isinstance(self.scope,Scope) or not self.scope.valid():
            raise ValueError("existing_scoped_demo_client_required")
    def leverage(self):
        """Authenticated read only: never call the legacy leverage setter."""
        self._check()
        r=self.broker._request("GET", f"/v2/products/{self.scope.product_id}/orders/leverage", auth=True)
        value=number(r["leverage"])
        if not 1<=value<=20:raise ValueError("unsupported_observed_leverage")
        return value
    def completed(self, *, count=720):
        self._check()
        if type(count) is not int or not 64<=count<=2000:raise ValueError("invalid_candle_count")
        now=int(self.clock()); boundary=now//300*300; start=boundary-count*300
        if start<=0:raise ValueError("invalid_candle_window")
        try:
            p=self.broker.product(self.scope.symbol)
            if p.get("id")!=self.scope.product_id or p.get("symbol")!=self.scope.symbol:
                raise ValueError("product_identity_changed")
            rows=self.broker._request("GET", "/v2/history/candles", params={
                "symbol":self.scope.symbol, "resolution":"5m", "start":start, "end":boundary})
            if not isinstance(rows,list) or len(rows)>count+1:raise ValueError("invalid_candle_response")
            bars={}
            for r in rows:
                stamp=integer(r["time"])
                if stamp%300 or stamp<start or stamp>boundary:raise ValueError("unexpected_candle_time")
                # API may include the current unfinished interval. Never use it.
                if stamp==boundary:continue
                if stamp in bars:raise ValueError("duplicate_candle")
                b=Bar(stamp, *(number(r[k]) for k in ("open","high","low","close","volume")))
                if not valid_bar(b):raise ValueError("invalid_candle")
                bars[stamp]=b
            if set(bars)!=set(range(start,boundary,300)):raise ValueError("completed_candle_gap")
            observed=int(self.clock())
            if not 0<=observed-now<=30 or observed//300*300!=boundary:
                raise ValueError("market_read_crossed_boundary")
            ordered=tuple(bars[t] for t in sorted(bars))
            warnings=[]
            if self.tape is not None:
                try:ordered=self.tape.attach(ordered,contract_units=number(p["contract_value"]))
                except Exception:warnings.append(warn("trade_tape_read_warning"))
            complete=all(b.prints is not None for b in ordered)
            if not complete:warnings.append(warn("complete_trade_tape_unavailable"))
            return Frame(ordered,boundary,observed,tuple(warnings),trade_tape_complete=complete)
        except Exception:
            # Exchange error text may contain secrets. Do not persist it.
            return Frame((),boundary,int(self.clock()),(warn("live_candles_retry_required"),))
