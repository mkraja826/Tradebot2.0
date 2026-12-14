# Gold V2.3 — isolated research development

Baseline: f06fcbc5920dce1a34ddff94bbccb153be89ec6b.
This directory is advisory/research-only and is not imported by the V2.2 runtime.
Implemented research policies: Trend Pullback (M07), Swing Continuation (M08),
and Structure Breakout (M09). All use pure entry planning and strategy-owned
advisory lifecycle decisions.
No exchange access, executable order submission, database migrations or service changes.
All inputs must be derived from completed observations in a future integration adapter.
Parameter defaults are research hypotheses, not validated for profitability.
The caller must provide an actual fill, current protective orders, original strategy
identity, confirmed swing evidence, cost estimates and extension count; persistence,
reconciliation, replay, execution integration and independent review remain pending.
A close decision is a research proposal only.

Run: python3 -m unittest discover -s research/gold_v23/tests -v

Swing Continuation: fresh higher-high/higher-low or mirrored short structure,
EMA/ADX/MACD momentum, anti-chasing and failed swing revision checks, cost-aware
risk sizing, Chandelier-style trailing that tightens when momentum decays,
cost break-even, target extension and contraction, invalidation, reversal,
profit giveback and time exits. Swing revision and extrema must be derived from
completed bars by a future adapter; a new ID per scan is not valid evidence.

Structure Breakout: direct and retest variants with completed candle body/wick
quality, ATR expansion, optional reliable relative volume, anti-chasing and
stable failed-range revision checks. Immutable originating range, structural
stop tightening after acceptance, cost-aware break-even, post-consolidation
measured-move target extension, rejection target contraction, range re-entry,
profit giveback and time exits. Inputs and range revision must be derived from
verified completed observations by a future integration adapter.

Validation: 27 Structure Breakout tests, 24 Swing Continuation regression tests,
and 18 Trend Pullback regression tests passed in separate isolated runs.
No historical profitability validation or execution integration.

Next: Volatility Expansion, VWAP Mean Reversion and Opening Range Breakout.
Keep current V2.2 frozen.
