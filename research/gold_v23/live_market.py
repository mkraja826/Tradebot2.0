"""Read-only operational market adapter using the existing demo client.

No credential construction, trade submission or account configuration. Candle
volume never substitutes for complete trade prints. Historical gaps are reported
without inventing candles; structurally valid volatility has no rejection threshold.
"""
from dataclasses import dataclass, replace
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
        """One bounded fresh read for transient candle failures, never stale fallback."""
        started=time.monotonic()
        frame=self._completed_once(count=count)
        retryable={"live_candle_product_read_failed","live_candle_exchange_read_failed",
                   "live_candle_response_shape","live_candle_latest_completed_missing"}
        if frame.bars or not retryable.intersection(w["code"] for w in frame.warnings):
            return frame
        # Never extend a slow read into an unbounded retry or mix candle windows.
        now=int(self.clock())
        if now//300*300!=frame.boundary or not 0<=now-frame.observed_at<=30:
            return frame
        if time.monotonic()-started>=5:
            return Frame((),frame.boundary,frame.observed_at,frame.warnings+(warn("live_candle_retry_budget_spent"),))
        second=self._completed_once(count=count)
        if second.boundary!=frame.boundary or not 0<=second.observed_at-now<=30:
            return Frame((),second.boundary,second.observed_at,
                (warn("live_candle_retry_crossed_boundary"),warn("live_candles_retry_required")))
        label="live_candle_retry_recovered" if second.bars else "live_candle_retry_exhausted"
        return replace(second,warnings=second.warnings+(warn(label),))

    def _completed_once(self, *, count=720):
        self._check()
        if type(count) is not int or not 64<=count<=2000:raise ValueError("invalid_candle_count")
        now=int(self.clock()); boundary=now//300*300; start=boundary-count*300
        if start<=300:raise ValueError("invalid_candle_window")
        warnings=[]
        def retry(reason):
            return Frame((),boundary,int(self.clock()),
                tuple(warnings+[warn(reason),warn("live_candles_retry_required")]))
        try:
            p=self.broker.product(self.scope.symbol)
        except Exception:
            return retry("live_candle_product_read_failed")
        if not isinstance(p,dict) or p.get("id")!=self.scope.product_id or p.get("symbol")!=self.scope.symbol:
            return retry("live_candle_product_identity_changed")
        try:
            # Delta may exclude the requested start candle; pad one interval and
            # use an end before the unfinished candle. Trim by exchange timestamps.
            rows=self.broker._request("GET", "/v2/history/candles", params={
                "symbol":self.scope.symbol, "resolution":"5m", "start":start-300, "end":boundary-1})
        except Exception:
            return retry("live_candle_exchange_read_failed")
        if not isinstance(rows,list) or len(rows)>count+2:
            return retry("live_candle_response_shape")
        bars={};conflicts=set();invalid=0;duplicates=0;outside=0
        for r in rows:
            try:
                stamp=integer(r["time"])
                # Padded and unfinished bars are never consumed.
                if stamp in (start-300,boundary):continue
                if stamp%300 or not start<=stamp<boundary:
                    outside+=1;continue
                b=Bar(stamp, *(number(r[k]) for k in ("open","high","low","close","volume")))
                if not valid_bar(b):raise ValueError("invalid_candle")
            except (ValueError,TypeError,KeyError,OverflowError,AttributeError):
                invalid+=1;continue
            if stamp in conflicts:continue
            if stamp in bars:
                if bars[stamp]==b:duplicates+=1;continue
                # Conflicting genuine responses cannot establish this interval.
                conflicts.add(stamp);bars.pop(stamp);continue
            bars[stamp]=b
        if invalid:warnings.append(warn("live_candle_invalid_rows_ignored"))
        if outside:warnings.append(warn("live_candle_outside_window_ignored"))
        if duplicates:warnings.append(warn("live_candle_identical_duplicates_ignored"))
        if conflicts:warnings.append(warn("live_candle_conflicting_rows_ignored"))
        if len(bars)!=count:warnings.append(warn("live_candle_history_gap"))
        observed=int(self.clock())
        if not 0<=observed-now<=30 or observed//300*300!=boundary:
            return retry("live_candle_read_crossed_boundary")
        # Do not pretend stale data is the latest completed interval. Old gaps,
        # however, must not discard all the genuine completed observations.
        if boundary-300 not in bars:return retry("live_candle_latest_completed_missing")
        ordered=tuple(bars[t] for t in sorted(bars))
        if self.tape is not None:
            try:ordered=self.tape.attach(ordered,contract_units=number(p["contract_value"]))
            except Exception:warnings.append(warn("trade_tape_read_warning"))
        if self.tape is not None:
            try:
                from .tape_continuity import supplement
                ordered=supplement(ordered,self.scope,number(p["contract_value"]))
            except Exception:warnings.append(warn("public_tape_read_warning"))
        complete=len(ordered)==count and all(b.prints is not None for b in ordered)
        if not complete:warnings.append(warn("complete_trade_tape_unavailable"))
        return Frame(ordered,boundary,observed,tuple(warnings),trade_tape_complete=complete)
