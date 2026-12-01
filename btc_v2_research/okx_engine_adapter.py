"""Preserve existing strategy scoring and execution authorization boundaries."""
import time
from btc_v2_research.okx_runtime import Runtime
from btc_v2_research.demo_intelligence import LiveObservation
from btc_v2_research.intraday_signals import signal
from btc_v2_research.weighted_features import evaluate

class Intelligence:
    def __init__(self, runtime=None):
        self.runtime=runtime if runtime is not None else Runtime()

    @property
    def error_type(self):
        return self.runtime.error

    def start(self):
        self.runtime.start()

    def close(self):
        return self.runtime.close()

    def evaluate(self,candles,*,clock=time.time):
        asof=clock()
        if not 0<=asof-candles["asof"]<=90:
            raise ValueError("stale_candle_collection")
        context=signal(candles["five"],candles["fifteen"],candles["hour"],asof)
        snapshot=self.runtime.registry.snapshot(asof)
        values=snapshot["observations"]
        # Liquidation coverage is not yet validated against live OKX.
        weighted=evaluate(context,asof,
            *(LiveObservation(values[k]) for k in ("flow","oi","funding","book")),
            liquidations=None)
        weighted["availability"]="live_local_session_observations"
        weighted["exchange_completeness_verified"]=False
        return dict(context=context,weighted=weighted,execution_eligible=False,
                    intelligence_diagnostics=dict(provider="okx_public",
                        feature_diagnostics=snapshot["diagnostics"],
                        available_count=snapshot["available_count"],
                        feature_count=snapshot["feature_count"],
                        exchange_completeness_verified=False))
