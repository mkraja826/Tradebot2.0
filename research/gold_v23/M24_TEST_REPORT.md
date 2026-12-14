# Gold V2.3 — M24 Independent Strategy Test Report

**Date:** 2026-12-14 (IST)  
**Baseline commit:** 1a392e36696eef653a2123a3ff5c569d32663df5  
**Environment:** Python 3.13.5, isolated temporary VM checkout.  
**Scope:** Delta India Demo XAUTUSD research code. No production connection or deployment.

## Results

| Strategy | Prior native tests | New directional/boundary tests | Passed |
|---|---:|---:|---:|
| Trend Pullback | 18 | 20 | 38 |
| Swing Continuation | 24 | 18 | 42 |
| Structure Breakout | 27 | 18 | 45 |
| Volatility Expansion | 29 | 18 | 47 |
| VWAP Mean Reversion | 33 | 18 | 51 |
| Opening Range Breakout | 33 | 18 | 51 |
| Total strategy-specific | 164 | 110 | 274 |

252 further shared-component and dashboard tests passed. Final combined run:
526 tests, 0 failures, 0 errors, 0 emitted ResourceWarnings, 4.836 seconds.
Previous suite: 416 tests. New matrix: 110 tests, including two rounding
regressions. Test counts are unit/integration cases, not trades or win rates.

## Directional validation matrix

Each of six strategies has separate long and short cases in each of nine
categories. The short fixtures reflect synthetic prices about a fixed center,
reverse signed signals and RSI and swap high/low and bid/ask. Each call uses
the actual native planner/manager, not a mock planner.

| Category | Cases | Verified |
|---|---:|---|
| Entry economics | 12 | Owner/version, side, bracket direction, costs, reward and risk budget |
| Adaptive stop | 12 | Protective direction, monotonicity and idempotent repeated update |
| Adaptive target | 12 | Protected extension with cap; VWAP contracts toward equilibrium |
| Exit and ownership | 12 | Actual strategy-specific failure reason; foreign owner and crossed bracket |
| Costs and edges | 12 | Excessive costs, insufficient budget, one-contract cap, NaN evidence |
| Regime arbitration and allocation | 12 | Natural fixture regime, real selection, shadow/disabled modes, demo-only budget caps |
| Profit retention | 12 | Bid/ask-side excursions, fees, giveback, protective proposal and origin priority |
| Loss recovery | 12 | Closed-trade loss classification, failed identity, fresh identity, independent reduced allocation |
| Regime score matrix | 12 | Five regime suitability values, adverse trend, wide spread, opening-session adjustment |
| Pullback fee rounding | 2 | Long/short fractional-tick cost coverage |
| Total | 110 | All passed |

Natural fixture regimes are trend for pullback/swing/structure, expansion for
volatility, range for VWAP, mixed plus London reference opening for ORB.
The five-regime score tests verify the configured scoring arithmetic and
penalties; they do not establish that every strategy qualifies in every regime.
The recovery case supplies a deliberately fresh synthetic identity on the next
scan inside the same completed-bar interval; this is not proof of live setup
provenance or actual re-entry behavior. Retention proposals use explicit
synthetic quote and fee inputs, not exchange orders.

## Findings and corrections

1. Baseline suite reproduced 16 SQLite unclosed-connection ResourceWarnings.
   Traceback and source audit identified fixture connections in
   test_strategy_analytics.py, test_strategy_control.py and test_trade_review.py.
   Python sqlite3 connection context managers handle transactions but do not
   close connections. Wrapped these fixture connections in contextlib.closing
   with the existing transaction context; commits/rollbacks remain intact.
   No persistent ledger or live database changed. The original 416 tests then
   passed with zero emitted ResourceWarnings.
2. Two new cost-rounding cases failed on initial run of 110 tests. Trend
   Pullback's fee break-even candidate was rounded outward, protecting $0.30
   per unit rather than the modeled $0.305 per unit with a $0.01 tick in both
   directions. Corrected only cost break-even rounding toward profit, to $0.31
   per unit; structural stop buffering remains outward and feasibility,
   monotonicity and bracket checks remain unchanged. No parameter tuning.
   All 526 tests then passed. This is a modeled cost level, not a guarantee
   of actual profit or fill price.

## Reproduction

From repository root:

    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests
    PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s research/gold_v23/tests -p test_independent_strategy_matrix.py -v

## Remaining release work

Synthetic tests and configured policy assertions do not validate historical
profitability, live data accuracy, market impact, actual slippage, funding,
partial positions, persistent open-position recovery or broker order behavior.
The six mirrored fixtures are not a statistical sample or an independent
third-party review. Live adapters, replay and walk-forward calibration,
dashboard browser runtime and actual PIN-auth acceptance, and consolidated
integration remain pending. No automatic execution, deletion, restart or
trading shutdown was introduced. No changes to frozen V2.2 runtime.
