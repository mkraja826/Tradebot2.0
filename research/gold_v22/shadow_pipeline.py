"""Use the existing three prototypes in the Gold research/shadow report only."""
from .signal_hypotheses import Bar, volatility_expansion, vwap_mean_reversion, opening_range_breakout, result
from .strategy_registry import FAMILIES


def evaluate(primary, as_of, *, trade_volume=None, session=None, policy=None):
    """Closed mark bars drive price hypotheses; VWAP needs traded-volume bars.

    Research failures stay within each strategy's observation. This module has
    no broker, engine, order, gate or position-management reference.
    """
    modes = dict(FAMILIES) if policy is None else policy["modes"]
    rows = primary.get(300,primary.get("300",[]))
    output = []
    def run(family, call):
        if modes.get(family)=="paused":
            output.append(result(family,"strategy_paused"));return
        try: value=call()
        except Exception: value=result(family,"input_unverified")
        value.update(mode=modes.get(family,"shadow"),closed_at=as_of//300*300)
        output.append(value)
    run("mark_volatility_expansion",lambda:volatility_expansion(rows,as_of))
    def vwap():
        if trade_volume is None or trade_volume.get("symbol")!="XAUTUSD" or trade_volume.get("environment")!="demo" or trade_volume.get("price_basis")!="traded":
            return result("mark_vwap_mean_reversion","volume_source_unverified")
        start=as_of//86400*86400
        return vwap_mean_reversion(trade_volume["bars"],as_of,
            source="externally_verified_xaut_trade_volume_candles",session_start=start,session_end=start+86400)
    run("mark_vwap_mean_reversion",vwap)
    run("mark_opening_range_breakout",lambda:opening_range_breakout(rows,as_of,
        session_start=session[0],session_end=session[1]) if session else
        result("mark_opening_range_breakout","outside_session"))
    return dict(symbol="XAUTUSD",environment="demo",mode="shadow",signals=output,
                execution_eligible=False,execution_effect="none")
